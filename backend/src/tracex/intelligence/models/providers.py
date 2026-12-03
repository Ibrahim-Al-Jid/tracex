"""Provider adapters. SDK objects and provider payloads stay inside this module."""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Protocol

import anthropic
import httpx
import httpx2
import openai
from google import genai
from google.genai import errors as google_errors
from google.genai import types as google_types

from tracex.intelligence.models.contracts import ErrorCode, GatewayError, Message, Usage
from tracex.intelligence.models.selector import ModelProfile

# SDK debug traces can contain request payloads or authorization headers.
for sdk_logger in ("openai", "anthropic", "google_genai", "google.genai", "httpx", "httpcore", "httpx2", "httpcore2"):
    logging.getLogger(sdk_logger).setLevel(logging.CRITICAL + 1)


@dataclass(frozen=True)
class ProviderInput:
    model: str
    profile: ModelProfile
    messages: tuple[Message, ...]
    max_output_tokens: int
    temperature: float | None

    @property
    def system(self) -> str | None:
        return self.messages[0].content if self.messages[0].role == "system" else None

    @property
    def conversation(self) -> tuple[Message, ...]:
        return self.messages[1:] if self.system is not None else self.messages


@dataclass(frozen=True)
class ProviderOutput:
    content: str = field(repr=False)
    usage: Usage


class Provider(Protocol):
    id: str
    remote_token_count: bool

    async def verify(self, key: str, model: str, timeout: float) -> None: ...
    async def count_tokens(self, key: str, payload: ProviderInput, timeout: float) -> int: ...
    async def generate(self, key: str, payload: ProviderInput, timeout: float) -> ProviderOutput: ...


class MalformedResponse(Exception):
    pass


class InvalidCredential(Exception):
    pass


class ModelNotAvailable(Exception):
    """The credential is valid but cannot reach the configured model.

    Raised by the adapters whose verification is a model lookup, because only a lookup can tell a
    key that lacks access to one model from a key the provider rejects outright.
    """


class ProviderEndpointError(Exception):
    """The provider answered 404 to a request that was not a model lookup, so the endpoint is wrong."""


def matches_model(returned_id: object, requested_id: str) -> bool:
    if not isinstance(returned_id, str):
        return False
    # Providers can resolve an exact alias to a dated snapshot of the same model.
    return returned_id == requested_id or re.fullmatch(
        re.escape(requested_id) + r"-(?:[0-9]{8}|[0-9]{4}-[0-9]{2}-[0-9]{2})", returned_id,
    ) is not None


def required_count(value: object) -> int:
    if type(value) is not int or value < 0:
        raise MalformedResponse
    return value


ERROR_MESSAGES: dict[ErrorCode, tuple[str, bool]] = {
    "invalid": ("The provider rejected the credentials.", False),
    "credential_expired": ("The provider credential has expired. Replace it before verifying again.", False),
    "revoked": ("The credential has been revoked by the provider. Replace it before verifying again.", False),
    "rate_limited": ("The provider is limiting requests. Try again later.", True),
    "unavailable": ("The model provider is temporarily unavailable.", True),
    "timeout": ("The model request timed out.", True),
    "malformed_response": ("The provider returned an invalid response.", False),
    "provider_error": ("The provider request failed.", False),
    "invalid_request": ("The selected model or generation parameters are not supported.", False),
    "budget_exceeded": ("The review has reached its model usage limit.", False),
    "cancelled": ("The model request was cancelled.", False),
    "duplicate_request": ("This model request has already been submitted for the review.", False),
    "connection_not_ready": ("A verified connection for the selected provider is required.", False),
    "model_not_available": ("The credential cannot use the selected model.", False),
    "credential_unavailable": ("The provider credential could not be read.", False),
    "deadline_exceeded": ("The request ran out of its own time limit.", False),
}


def error_for(code: ErrorCode) -> GatewayError:
    message, retryable = ERROR_MESSAGES[code]
    return GatewayError(code=code, message=message, retryable=retryable)


def status_code(exc: Exception) -> int | None:
    """The HTTP status the provider answered with, when the exception carries one."""
    if isinstance(exc, (openai.APIStatusError, anthropic.APIStatusError)):
        return exc.status_code
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code
    if isinstance(exc, google_errors.APIError):
        return exc.code
    return None


def normalize_error(exc: Exception) -> GatewayError:
    if isinstance(exc, ModelNotAvailable):
        return error_for("model_not_available")
    if isinstance(exc, ProviderEndpointError):
        return error_for("provider_error")
    if isinstance(exc, InvalidCredential):
        return error_for("invalid")
    if isinstance(exc, (TimeoutError, httpx.TimeoutException, httpx2.TimeoutException, openai.APITimeoutError, anthropic.APITimeoutError)):
        return error_for("timeout")
    if isinstance(exc, (httpx.TransportError, httpx2.TransportError, openai.APIConnectionError, anthropic.APIConnectionError)):
        return error_for("unavailable")
    if isinstance(exc, (MalformedResponse, ValueError, AttributeError, openai.APIResponseValidationError,
                        anthropic.APIResponseValidationError)):
        return error_for("malformed_response")
    if isinstance(exc, google_errors.APIError) and isinstance(exc.details, dict):
        # Gemini's API returns 400 for some invalid API keys.
        error = exc.details.get("error", exc.details)
        details = error.get("details", []) if isinstance(error, dict) else []
        if isinstance(details, list):
            for item in details:
                if isinstance(item, dict) and item.get("reason") == "API_KEY_EXPIRED":
                    return error_for("credential_expired")
            if any(isinstance(item, dict) and item.get("reason") == "API_KEY_INVALID" for item in details):
                return error_for("invalid")
    status = status_code(exc)
    if status == 401:
        return error_for("invalid")
    if status == 403:
        # A 403 is a key problem unless a model lookup turned it into ModelNotAvailable first.
        return error_for("invalid")
    if status == 404:
        # Every remaining call that can answer 404 is a call about one model, so the model is what is missing.
        return error_for("model_not_available")
    if status == 429:
        return error_for("rate_limited")
    if status == 408:
        return error_for("timeout")
    if status is not None and status >= 500:
        return error_for("unavailable")
    return error_for("provider_error")


def definitive_response(exc: Exception) -> bool:
    """True when the provider answered with a status code, so the call itself did no work.

    A timeout or a dropped connection is not definitive: the provider may have processed and billed
    the request, so its reservation has to stay charged.
    """
    return isinstance(exc, (openai.APIStatusError, anthropic.APIStatusError, google_errors.APIError, httpx.HTTPStatusError))


def retry_after(exc: Exception) -> float:
    if not isinstance(exc, (openai.APIStatusError, anthropic.APIStatusError, google_errors.APIError, httpx.HTTPStatusError)):
        return 0
    response = exc.response
    if response is None or not hasattr(response, "headers"):
        return 0
    value = response.headers.get("retry-after")
    if not value:
        return 0
    if re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,6})?", value):
        return float(value)
    try:
        until = parsedate_to_datetime(value)
        if until.tzinfo is None:
            until = until.replace(tzinfo=UTC)
        return max(0.0, (until - datetime.now(UTC)).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return 0


class OpenAIProvider:
    id = "openai"
    remote_token_count = True

    @staticmethod
    def client(key: str, timeout: float) -> openai.AsyncOpenAI:
        return openai.AsyncOpenAI(api_key=key, timeout=timeout, max_retries=0, base_url="https://api.openai.com/v1")

    @staticmethod
    def inputs(payload: ProviderInput) -> openai.types.responses.ResponseInputParam:
        return [{"role": message.role, "content": message.content} for message in payload.messages]

    async def verify(self, key: str, model: str, timeout: float) -> None:
        try:
            async with self.client(key, timeout) as client:
                result = await client.models.retrieve(model)
        except Exception as exc:
            # This is a model lookup, so a 403 or 404 means the key cannot reach this model.
            if status_code(exc) in {403, 404}:
                raise ModelNotAvailable from exc
            raise
        if result.object != "model" or not matches_model(result.id, model):
            raise MalformedResponse

    async def count_tokens(self, key: str, payload: ProviderInput, timeout: float) -> int:
        async with self.client(key, timeout) as client:
            result = await client.responses.input_tokens.count(model=payload.model, input=self.inputs(payload))
        return required_count(result.input_tokens)

    async def generate(self, key: str, payload: ProviderInput, timeout: float) -> ProviderOutput:
        async with self.client(key, timeout) as client:
            result = await client.responses.create(
                model=payload.model, input=self.inputs(payload), max_output_tokens=payload.max_output_tokens,
                temperature=payload.temperature if payload.temperature is not None else openai.omit, store=False,
            )
        usage = result.usage
        return ProviderOutput(result.output_text, Usage(
            input_tokens=usage.input_tokens, output_tokens=usage.output_tokens, total_tokens=usage.total_tokens,
        ) if usage else Usage())


class AnthropicProvider:
    id = "anthropic"
    remote_token_count = True

    @staticmethod
    def client(key: str, timeout: float) -> anthropic.AsyncAnthropic:
        return anthropic.AsyncAnthropic(
            api_key=key, timeout=timeout, max_retries=0, base_url="https://api.anthropic.com", open_telemetry=False,
        )

    @staticmethod
    def inputs(payload: ProviderInput) -> list[anthropic.types.MessageParam]:
        return [
            anthropic.types.AssistantMessageParam(role="assistant", content=message.content)
            if message.role == "assistant" else anthropic.types.UserMessageParam(role="user", content=message.content)
            for message in payload.conversation
        ]

    async def verify(self, key: str, model: str, timeout: float) -> None:
        try:
            async with self.client(key, timeout) as client:
                result = await client.models.retrieve(model)
        except Exception as exc:
            # This is a model lookup, so a 403 or 404 means the key cannot reach this model.
            if status_code(exc) in {403, 404}:
                raise ModelNotAvailable from exc
            raise
        if result.type != "model" or not matches_model(result.id, model):
            raise MalformedResponse

    async def count_tokens(self, key: str, payload: ProviderInput, timeout: float) -> int:
        async with self.client(key, timeout) as client:
            result = await client.messages.count_tokens(
                model=payload.model, messages=self.inputs(payload), system=payload.system or anthropic.omit,
            )
        return required_count(result.input_tokens)

    async def generate(self, key: str, payload: ProviderInput, timeout: float) -> ProviderOutput:
        async with self.client(key, timeout) as client:
            result = await client.messages.create(
                model=payload.model, messages=self.inputs(payload), system=payload.system or anthropic.omit,
                max_tokens=payload.max_output_tokens,
                # The SDK omits temperature for current Claude models. Only opt in for a legacy profile
                # where the server catalogue explicitly allows this request parameter.
                extra_body={"temperature": payload.temperature} if payload.temperature is not None else None,
            )
        content = "".join(block.text for block in result.content if block.type == "text")
        usage = result.usage
        if usage is None:
            return ProviderOutput(content, Usage())
        input_tokens = required_count(usage.input_tokens)
        input_tokens += usage.cache_creation_input_tokens or 0
        input_tokens += usage.cache_read_input_tokens or 0
        output_tokens = required_count(usage.output_tokens)
        return ProviderOutput(content, Usage(input_tokens=input_tokens, output_tokens=output_tokens,
                                             total_tokens=input_tokens + output_tokens))


class GeminiProvider:
    id = "gemini"
    remote_token_count = True

    @staticmethod
    def client(key: str, timeout: float) -> genai.Client:
        return genai.Client(api_key=key, vertexai=False, http_options=google_types.HttpOptions(
            timeout=max(1, int(timeout * 1000)), retry_options=google_types.HttpRetryOptions(attempts=1),
            base_url="https://generativelanguage.googleapis.com",
        ))

    @staticmethod
    def inputs(payload: ProviderInput) -> list[google_types.Content]:
        return [
            google_types.Content(role="model" if m.role == "assistant" else "user",
                                 parts=[google_types.Part(text=m.content)])
            for m in payload.conversation
        ]

    async def verify(self, key: str, model: str, timeout: float) -> None:
        try:
            async with self.client(key, timeout).aio as client:
                result = await client.models.get(model=model)
        except Exception as exc:
            # This is a model lookup, so a 403 or 404 means the key cannot reach this model.
            if status_code(exc) in {403, 404}:
                raise ModelNotAvailable from exc
            raise
        if result.name != f"models/{model}":
            raise MalformedResponse
        if result.supported_actions is not None and "generateContent" not in result.supported_actions:
            raise MalformedResponse

    async def count_tokens(self, key: str, payload: ProviderInput, timeout: float) -> int:
        contents = self.inputs(payload)
        # The Gemini Developer API does not accept system_instruction in CountTokensConfig.
        # Count the system text as an extra turn and reserve headroom for framing differences.
        if payload.system is not None:
            contents.insert(0, google_types.Content(role="user", parts=[google_types.Part(text=payload.system)]))
        async with self.client(key, timeout).aio as client:
            result = await client.models.count_tokens(model=payload.model, contents=contents)
        return required_count(result.total_tokens) + (16 if payload.system is not None else 0)

    async def generate(self, key: str, payload: ProviderInput, timeout: float) -> ProviderOutput:
        allowance = payload.profile.thinking_budget
        level = payload.profile.thinking_level
        thinking = google_types.ThinkingConfig(
            thinking_budget=allowance, thinking_level=google_types.ThinkingLevel(level) if level is not None else None,
        ) if allowance is not None or level is not None else None
        async with self.client(key, timeout).aio as client:
            result = await client.models.generate_content(
                model=payload.model, contents=self.inputs(payload), config=google_types.GenerateContentConfig(
                    system_instruction=payload.system, max_output_tokens=payload.max_output_tokens,
                    temperature=payload.temperature, candidate_count=1,
                    thinking_config=thinking,
                ),
            )
        usage = result.usage_metadata
        return ProviderOutput(result.text or "", Usage(
            input_tokens=usage.prompt_token_count,
            output_tokens=(usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)
            if usage.candidates_token_count is not None or usage.thoughts_token_count is not None else None,
            total_tokens=usage.total_token_count,
        ) if usage else Usage())


class OpenRouterProvider:
    id = "openrouter"
    remote_token_count = False

    @staticmethod
    def client(key: str, timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url="https://openrouter.ai/api/v1/", timeout=timeout,
                                 headers={"Authorization": f"Bearer {key}"})

    async def verify(self, key: str, model: str, timeout: float) -> None:
        try:
            async with self.client(key, timeout) as client:
                response = await client.get("key")
                response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            # Checking a key is not a model lookup, so a 404 here is a wrong endpoint or base URL.
            if exc.response.status_code == 404:
                raise ProviderEndpointError from exc
            raise
        body = response.json()
        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, dict) or not isinstance(data.get("is_management_key"), bool):
            raise MalformedResponse
        provisioning = data.get("is_provisioning_key", False)
        if not isinstance(provisioning, bool):
            raise MalformedResponse
        if data["is_management_key"] or provisioning:
            raise InvalidCredential

    async def count_tokens(self, key: str, payload: ProviderInput, timeout: float) -> int:
        # OpenRouter reports usage after generation. Reserve UTF-8 bytes plus room for chat framing
        # before sending text to the single configured upstream. Reconcile against returned usage.
        return 256 + sum(32 + len(message.content.encode("utf-8")) for message in payload.messages)

    async def generate(self, key: str, payload: ProviderInput, timeout: float) -> ProviderOutput:
        upstream = payload.profile.openrouter_upstream
        if upstream is None:
            raise ValueError("OpenRouter models require a configured upstream.")
        body: dict[str, object] = {
            "model": payload.model,
            "messages": [message.model_dump() for message in payload.messages],
            "max_completion_tokens": payload.max_output_tokens,
            "stream": False,
            "provider": {
                "only": [upstream], "allow_fallbacks": False, "require_parameters": True,
                "data_collection": "deny", "zdr": True,
            },
        }
        if payload.temperature is not None:
            body["temperature"] = payload.temperature
        async with self.client(key, timeout) as client:
            response = await client.post("chat/completions", json=body)
            response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise MalformedResponse
        if data.get("error") is not None:
            error = data["error"]
            code = error.get("code") if isinstance(error, dict) else None
            if type(code) is not int or not 400 <= code <= 599:
                raise MalformedResponse
            failed = httpx.Response(code, request=response.request, headers=response.headers)
            raise httpx.HTTPStatusError("OpenRouter generation failed.", request=response.request, response=failed)
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise MalformedResponse
        if choices[0].get("finish_reason") == "error":
            raise MalformedResponse
        message = choices[0].get("message")
        content = message.get("content") if isinstance(message, dict) else None
        usage = data.get("usage")
        if not isinstance(content, str) or (usage is not None and not isinstance(usage, dict)):
            raise MalformedResponse
        counts = usage or {}
        return ProviderOutput(content, Usage(
            input_tokens=counts.get("prompt_tokens"), output_tokens=counts.get("completion_tokens"),
            total_tokens=counts.get("total_tokens"),
        ))


class FakeProvider:
    """Development/test adapter, never registered outside development by default."""

    id = "fake"
    remote_token_count = True

    async def verify(self, key: str, model: str, timeout: float) -> None:
        await asyncio.sleep(0)

    async def count_tokens(self, key: str, payload: ProviderInput, timeout: float) -> int:
        return sum(len(message.content.encode()) for message in payload.messages)

    async def generate(self, key: str, payload: ProviderInput, timeout: float) -> ProviderOutput:
        count = await self.count_tokens(key, payload, timeout)
        return ProviderOutput("Development provider response.", Usage(input_tokens=count, output_tokens=4, total_tokens=count + 4))
