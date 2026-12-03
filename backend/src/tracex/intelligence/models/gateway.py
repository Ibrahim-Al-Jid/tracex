"""The only provider entry point for model connections and future review specialists."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from functools import partial
from time import monotonic
from typing import Literal
from uuid import UUID

from tracex.core.limits import Limits
from tracex.infrastructure.secrets.store import SecretStore, SecretStoreUnavailable
from tracex.intelligence.models.budget import Reservation, ReviewBudget
from tracex.intelligence.models.contracts import (
    ErrorCode,
    GatewayError,
    GenerationRequest,
    GenerationResponse,
    VerificationErrorCode,
    VerificationResult,
    VerificationStatus,
    verification_message,
)
from tracex.intelligence.models.providers import (
    AnthropicProvider,
    FakeProvider,
    GeminiProvider,
    OpenAIProvider,
    OpenRouterProvider,
    Provider,
    ProviderInput,
    ProviderOutput,
    definitive_response,
    error_for,
    normalize_error,
    retry_after,
)
from tracex.intelligence.models.selector import ModelProfile, ModelSelector, ProviderProfile

log = logging.getLogger(__name__)

VERIFICATION_FAILURES: dict[ErrorCode, tuple[VerificationStatus, VerificationErrorCode]] = {
    "invalid": ("invalid", "authentication_failed"),
    "credential_expired": ("invalid", "credential_expired"),
    "revoked": ("revoked", "credential_revoked"),
    "rate_limited": ("rate_limited", "rate_limited"),
    "unavailable": ("unavailable", "provider_unavailable"),
    "timeout": ("timeout", "verification_timeout"),
    "malformed_response": ("malformed_response", "malformed_response"),
    "model_not_available": ("model_not_available", "model_not_available"),
}


class ReviewCancelled(Exception):
    pass


@dataclass(frozen=True)
class ModelConnection:
    """An account-scoped connection read by trusted application code."""

    provider: str
    secret_ref: str = field(repr=False)
    status: str
    id: UUID | None = None
    account_id: UUID | None = None


@dataclass(frozen=True)
class ModelUsageRecord:
    """One gateway call in the shape the model_usage table stores: tokens and cost, never prompts."""

    request_id: UUID
    provider: str
    model: str | None
    status: Literal["completed", "error", "cancelled"]
    error_code: str | None
    input_tokens: int | None
    output_tokens: int | None
    charged_tokens: int
    cost: Decimal | None
    duration_seconds: float


class ModelGateway:
    def __init__(self, selector: ModelSelector, secrets: SecretStore, limits: Limits, providers: Iterable[Provider], *,
                 verification_timeout: float = 10, is_current_ready: Callable[[ModelConnection], bool] | None = None,
                 usage_sink: Callable[[ModelUsageRecord], None] | None = None) -> None:
        self.selector = selector
        self.secrets = secrets
        self.limits = limits
        self.verification_timeout = verification_timeout
        self.is_current_ready = is_current_ready
        self.usage_sink = usage_sink
        self.providers = {provider.id: provider for provider in providers}

    def profile(self, provider: str) -> ProviderProfile | None:
        return self.selector.profiles.get(provider) if provider in self.providers else None

    def new_budget(self) -> ReviewBudget:
        return ReviewBudget(self.limits.model_calls_per_review, self.limits.total_tokens_per_review)

    async def verify(self, connection: ModelConnection) -> VerificationResult:
        started = monotonic()

        def result(status: VerificationStatus, code: VerificationErrorCode | None = None) -> VerificationResult:
            return VerificationResult(
                provider=connection.provider, status=status, verified_at=datetime.now(UTC), error_code=code,
                message=verification_message(status, code), duration_ms=int((monotonic() - started) * 1000),
            )

        if connection.status == "revoked":
            return result("revoked", "credential_revoked")
        profile = self.profile(connection.provider)
        if profile is None:
            return result("error", "unsupported_provider")
        model, settings = next(iter(profile.models.items()))
        deadline = started + min(self.verification_timeout, settings.timeout_seconds)
        try:
            key = await _run(lambda: asyncio.to_thread(self.secrets.get, connection.secret_ref), deadline, None)
        except TimeoutError:
            return result("timeout", "verification_timeout")
        except (KeyError, OSError, SecretStoreUnavailable):
            return result("unavailable", "credential_unavailable")
        except Exception:
            return result("error", "verification_failed")

        adapter = self.providers[connection.provider]
        for attempt in range(3):
            try:
                await _run(lambda: adapter.verify(key, model, deadline - monotonic()), deadline, None)
            except Exception as exc:
                error = normalize_error(exc, verification=True)
                status, code = VERIFICATION_FAILURES.get(error.code, ("error", "verification_failed"))
                if status not in {"rate_limited", "unavailable"} or attempt == 2:
                    return result(status, code)
                delay = max(0.25 * 2 ** attempt, retry_after(exc))
                if delay >= deadline - monotonic():
                    return result(status, code)
                try:
                    await _run(partial(asyncio.sleep, delay), deadline, None)
                except TimeoutError:
                    return result("timeout", "verification_timeout")
            else:
                return result("ready")
        raise AssertionError("The final verification attempt must return.")

    async def _current_ready(self, connection: ModelConnection, deadline: float, cancelled: asyncio.Event | None) -> bool:
        policy = self.is_current_ready
        return policy is None or await _run(lambda: asyncio.to_thread(policy, connection), deadline, cancelled)

    async def generate(self, connection: ModelConnection, request: GenerationRequest, budget: ReviewBudget,
                       request_id: UUID, cancelled: asyncio.Event | None = None) -> GenerationResponse:
        """Run one logical generation request and record its usage.

        The same ``request_id`` may be retried after a failed attempt; a duplicate of an in-flight or
        completed request is refused without touching the request's recorded state.
        """
        response = await self._dispatch(connection, request, budget, request_id, cancelled)
        await self._record(response, request_id)
        return response

    async def _record(self, response: GenerationResponse, request_id: UUID) -> None:
        if self.usage_sink is None:
            return
        if response.error is not None and response.error.code == "duplicate_request":
            return  # a refused duplicate never reached the provider, so it is not a call to account for
        record = ModelUsageRecord(
            request_id=request_id, provider=response.provider, model=response.model, status=response.status,
            error_code=response.error.code if response.error is not None else None,
            input_tokens=response.usage.input_tokens, output_tokens=response.usage.output_tokens,
            charged_tokens=response.charged_tokens, cost=response.cost,
            duration_seconds=response.duration_seconds,
        )
        try:
            await asyncio.to_thread(self.usage_sink, record)
        except Exception:
            # Accounting must never turn a completed generation into a failure; the gap is logged.
            log.warning("Model usage could not be recorded for review accounting.")

    async def _dispatch(self, connection: ModelConnection, request: GenerationRequest, budget: ReviewBudget,
                        request_id: UUID, cancelled: asyncio.Event | None) -> GenerationResponse:
        started = monotonic()
        model = request.model
        charged = 0

        def refuse(code: ErrorCode) -> GenerationResponse:
            """Answer without changing the request's recorded state (duplicates)."""
            return GenerationResponse(
                provider=request.provider, model=model, status="cancelled" if code == "cancelled" else "error",
                duration_seconds=monotonic() - started, error=error_for(code), charged_tokens=charged,
            )

        def failure(code: ErrorCode) -> GenerationResponse:
            """Answer and let the same logical request be retried later."""
            budget.fail(request_id)
            return refuse(code)

        if not budget.begin(request_id):
            return refuse("duplicate_request")
        if cancelled is not None and cancelled.is_set():
            return failure("cancelled")
        if connection.status != "ready" or connection.provider != request.provider:
            return failure("connection_not_ready")
        adapter = self.providers.get(request.provider)
        if adapter is None:
            return failure("invalid_request")
        try:
            model, profile, output_limit, timeout, temperature = self.selector.select(request)
        except (KeyError, ValueError):
            return failure("invalid_request")
        if output_limit + (profile.thinking_budget or 0) > budget.token_limit:
            return failure("budget_exceeded")

        deadline = started + timeout
        payload = ProviderInput(model, profile, request.messages, output_limit, temperature)
        try:
            if not await self._current_ready(connection, deadline, cancelled):
                return failure("connection_not_ready")
            key = await _run(lambda: asyncio.to_thread(self.secrets.get, connection.secret_ref), deadline, cancelled)
        except ReviewCancelled:
            return failure("cancelled")
        except TimeoutError:
            return failure("timeout")
        except Exception:
            return failure("unavailable")

        # Counting input tokens is a metadata request: it never produces output and spends no call slot.
        if budget.exhausted:
            return failure("budget_exceeded")
        try:
            if adapter.remote_token_count and not await self._current_ready(connection, deadline, cancelled):
                return failure("connection_not_ready")
            input_tokens = await _run(lambda: adapter.count_tokens(key, payload, deadline - monotonic()), deadline, cancelled)
            if type(input_tokens) is not int or input_tokens < 0:
                return failure("malformed_response")
        except ReviewCancelled:
            return failure("cancelled")
        except Exception as exc:
            return failure(normalize_error(exc).code)

        reserved = input_tokens + output_limit + (profile.thinking_budget or 0)
        reservation: Reservation | None = None
        for attempt in range(3):
            try:
                if cancelled is not None and cancelled.is_set():
                    return failure("cancelled")
                if monotonic() >= deadline:
                    return failure("timeout")
                if not await self._current_ready(connection, deadline, cancelled):
                    return failure("connection_not_ready")
                reservation = budget.reserve(reserved)
                if reservation is None:
                    return failure("budget_exceeded")
                charged = reservation.tokens
                output = await _run(lambda: adapter.generate(key, payload, deadline - monotonic()), deadline, cancelled)
            except ReviewCancelled:
                # The call was dispatched, so its reservation stays charged.
                return failure("cancelled")
            except Exception as exc:
                error = normalize_error(exc)
                unknown = not definitive_response(exc)
                if not error.retryable or attempt == 2:
                    if not unknown and reservation is not None:
                        # A definitive rejection was not billed by the provider.
                        budget.release(reservation)
                        charged = 0
                    return failure(error.code)
                if reservation is not None:
                    if unknown:
                        # The outcome is unknown, so the reservation stays charged; the retry reserves again.
                        reservation = None
                    else:
                        budget.release(reservation)
                        charged = 0
                        reservation = None
                delay = max(0.25 * 2 ** attempt, retry_after(exc))
                if delay >= deadline - monotonic():
                    return failure(error.code)
                try:
                    await _run(partial(asyncio.sleep, delay), deadline, cancelled)
                except ReviewCancelled:
                    return failure("cancelled")
                except TimeoutError:
                    return failure("timeout")
                continue
            assert reservation is not None
            response = _complete(output, budget, reservation, started, request.provider, model, profile)
            if response.status == "completed":
                budget.complete(request_id)
            else:
                budget.fail(request_id)
            return response
        raise AssertionError("The final generation attempt must return.")


def _complete(output: ProviderOutput, budget: ReviewBudget, reservation: Reservation, started: float,
              provider: str, model: str, profile: ModelProfile) -> GenerationResponse:
    usage = output.usage
    error: GatewayError | None = None
    total = usage.total_tokens
    if usage.input_tokens is not None and usage.output_tokens is not None:
        components = usage.input_tokens + usage.output_tokens
        total = max(total or 0, components)
        if usage.total_tokens is None:
            usage = usage.model_copy(update={"total_tokens": total})
    cost = profile.cost_for(usage.input_tokens, usage.output_tokens)
    charged = reservation.tokens
    if total is not None:
        budget.settle(reservation, total, cost)
        charged = total
        if total > reservation.tokens:
            error = error_for("budget_exceeded")
    if error is None and (not isinstance(output.content, str) or not output.content.strip()):
        error = error_for("malformed_response")
    return GenerationResponse(provider=provider, model=model, duration_seconds=monotonic() - started,
                              status="completed" if error is None else "error", content=output.content if error is None else None,
                              usage=usage, error=error, charged_tokens=charged, cost=cost)


async def _run[T](operation: Callable[[], Awaitable[T]], deadline: float, cancelled: asyncio.Event | None) -> T:
    if cancelled is not None and cancelled.is_set():
        raise ReviewCancelled
    async with asyncio.timeout_at(asyncio.get_running_loop().time() + max(0.0, deadline - monotonic())):
        if deadline <= monotonic():
            raise TimeoutError
        if cancelled is None:
            return await operation()

        async def execute() -> T:
            return await operation()

        call = asyncio.create_task(execute())
        stop = asyncio.create_task(cancelled.wait())
        try:
            await asyncio.wait((call, stop), return_when=asyncio.FIRST_COMPLETED)
            if cancelled.is_set():
                raise ReviewCancelled
            return call.result()
        finally:
            call.cancel()
            stop.cancel()
            await asyncio.gather(call, stop, return_exceptions=True)


def create_gateway(selector: ModelSelector, secrets: SecretStore, limits: Limits, *, development: bool,
                   verification_timeout: float = 10,
                   is_current_ready: Callable[[ModelConnection], bool] | None = None,
                   usage_sink: Callable[[ModelUsageRecord], None] | None = None) -> ModelGateway:
    providers: list[Provider] = [OpenAIProvider(), AnthropicProvider(), GeminiProvider(), OpenRouterProvider()]
    if development:
        providers.append(FakeProvider())
    return ModelGateway(selector, secrets, limits, providers, verification_timeout=verification_timeout,
                        is_current_ready=is_current_ready, usage_sink=usage_sink)
