"""Model gateway and secret boundary tests with synthetic credentials and SDK responses."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import anthropic
import httpx
import httpx2
import openai
import pytest
from google import genai
from google.genai import types as google_types

from tracex.core.limits import load_limits
from tracex.infrastructure.secrets.aws import AwsSecretStore
from tracex.intelligence.models.budget import ReviewBudget
from tracex.intelligence.models.contracts import GenerationRequest, Message, Usage
from tracex.intelligence.models.gateway import ModelConnection, ModelGateway, create_gateway
from tracex.intelligence.models.providers import AnthropicProvider, GeminiProvider, OpenAIProvider, OpenRouterProvider, ProviderOutput
from tracex.intelligence.models.selector import ModelSelector

CANARY = "synthetic-private-value-654321"
CONNECTION = ModelConnection("openai", "secret://test", "ready")


def request(**overrides):
    return GenerationRequest.model_validate({
        "provider": "openai", "messages": [{"role": "user", "content": "test"}],
        "max_output_tokens": 16, **overrides,
    })


def response_error(status, details=CANARY):
    response = httpx2.Response(status, request=httpx2.Request("POST", "https://api.openai.com/v1/responses"))
    return openai.APIStatusError(details, response=response, body={"message": details})


def gateway(**overrides):
    adapter = SimpleNamespace(
        id="openai", remote_token_count=True, verify=AsyncMock(), count_tokens=AsyncMock(return_value=10),
        generate=AsyncMock(return_value=ProviderOutput("answer", Usage(input_tokens=10, output_tokens=5, total_tokens=15))),
    )
    for name, value in overrides.items():
        setattr(adapter, name, value)
    secrets = Mock()
    secrets.get.return_value = CANARY
    return ModelGateway(ModelSelector.load(), secrets, load_limits(), [adapter]), adapter


@pytest.mark.parametrize(("status", "expected"), [(401, "invalid"), (429, "rate_limited"), (503, "unavailable"), (404, "error")])
def test_verification_statuses(status, expected):
    model_gateway, adapter = gateway(verify=AsyncMock(side_effect=response_error(status)))
    result = asyncio.run(model_gateway.verify(CONNECTION))
    assert result.status == expected
    assert result.verified_at.tzinfo is not None and result.duration_ms >= 0
    assert result.error_code is not None and CANARY not in result.model_dump_json()
    assert adapter.verify.await_count == (3 if status in {429, 503} else 1)
    assert adapter.verify.await_args.args[0] == CANARY


def test_budget_counts_attempts_including_preflight_and_keeps_unknown_usage_reserved():
    model_gateway, adapter = gateway(generate=AsyncMock(return_value=ProviderOutput("answer", Usage())))
    budget = ReviewBudget(3, 26)
    request_id = uuid4()
    first = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, request_id))
    assert first.status == "completed" and first.usage.total_tokens is None
    duplicate = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, request_id))
    assert duplicate.error.code == "duplicate_request"
    over = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert over.error.code == "budget_exceeded"
    assert budget.usage.requests == 3 and budget.usage.charged_tokens == 26
    adapter.generate.assert_awaited_once()


def test_parallel_calls_share_atomic_budget_and_charge_actual_usage():
    async def run():
        model_gateway, adapter = gateway()
        started = asyncio.Event()
        finish = asyncio.Event()

        async def hold(*args):
            started.set()
            await finish.wait()
            return ProviderOutput("answer", Usage(input_tokens=10, output_tokens=1))

        adapter.generate.side_effect = hold
        budget = ReviewBudget(12, 30)
        first = asyncio.create_task(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
        await started.wait()
        second = await model_gateway.generate(CONNECTION, request(), budget, uuid4())
        assert second.error.code == "budget_exceeded"
        finish.set()
        assert (await first).usage.total_tokens == 11
        assert budget.usage.charged_tokens == 11
        adapter.generate.assert_awaited_once()

    asyncio.run(run())


def test_cancellation_aborts_dispatch_and_keeps_the_dispatched_attempt_charged():
    async def run():
        model_gateway, adapter = gateway()
        cancelled = asyncio.Event()

        async def interrupted(*args):
            cancelled.set()
            await asyncio.sleep(30)

        adapter.generate.side_effect = interrupted
        budget = model_gateway.new_budget()
        result = await model_gateway.generate(CONNECTION, request(), budget, uuid4(), cancelled)
        assert result.status == "cancelled"
        assert budget.usage.requests == 2 and budget.usage.charged_tokens == 26
        adapter.generate.assert_awaited_once()

    asyncio.run(run())


def test_retry_is_bounded_and_errors_are_sanitized():
    model_gateway, adapter = gateway(generate=AsyncMock(side_effect=[response_error(429), response_error(401)]))
    budget = model_gateway.new_budget()
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert result.error.code == "invalid"
    assert CANARY not in result.model_dump_json()
    assert adapter.generate.await_count == 2
    assert budget.usage.requests == 3 and budget.usage.charged_tokens == 52


def test_rate_limit_retry_after_beyond_deadline_does_not_dispatch_again():
    failure = response_error(429)
    failure.response.headers["retry-after"] = "120"
    model_gateway, adapter = gateway(generate=AsyncMock(side_effect=failure))
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), model_gateway.new_budget(), uuid4()))
    assert result.error.code == "rate_limited"
    adapter.generate.assert_awaited_once()


def test_provider_usage_above_reservation_stops_the_remaining_review():
    output = ProviderOutput("answer", Usage(input_tokens=11, output_tokens=16, total_tokens=27))
    model_gateway, adapter = gateway(generate=AsyncMock(return_value=output))
    budget = model_gateway.new_budget()
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert result.error.code == "budget_exceeded"
    assert budget.usage.charged_tokens == 27
    assert asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4())).error.code == "budget_exceeded"
    adapter.count_tokens.assert_awaited_once()
    adapter.generate.assert_awaited_once()


def test_dispatch_rejects_unverified_connections_unknown_models_and_bad_counts():
    model_gateway, adapter = gateway(count_tokens=AsyncMock(return_value=None))
    budget = model_gateway.new_budget()
    pending = ModelConnection("openai", "secret://test", "pending_verification")
    assert asyncio.run(model_gateway.generate(pending, request(), budget, uuid4())).error.code == "connection_not_ready"
    assert asyncio.run(model_gateway.generate(CONNECTION, request(model="unknown"), budget, uuid4())).error.code == "invalid_request"
    assert asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4())).error.code == "malformed_response"
    adapter.generate.assert_not_awaited()


def test_timeout_covers_the_full_attempt_and_leaves_no_background_retry():
    model_gateway, adapter = gateway(generate=AsyncMock(side_effect=lambda *args: None))

    async def slow(*args):
        await asyncio.sleep(10)

    adapter.generate.side_effect = slow
    result = asyncio.run(model_gateway.generate(CONNECTION, request(timeout_seconds=0.05), model_gateway.new_budget(), uuid4()))
    assert result.error.code == "timeout"
    adapter.generate.assert_awaited_once()


@pytest.mark.parametrize(("adapter_cls", "provider", "expected"), [
    (OpenAIProvider, "openai", 12), (AnthropicProvider, "anthropic", 12), (GeminiProvider, "gemini", 12),
])
def test_three_adapters_normalize_sdk_payloads(monkeypatch, adapter_cls, provider, expected):
    adapter = adapter_cls()
    model = next(iter(ModelSelector.load().profiles[provider].models))
    sdk = SimpleNamespace()
    sdk.models = SimpleNamespace(
        retrieve=AsyncMock(return_value=SimpleNamespace(id=model, object="model", type="model")),
        get=AsyncMock(return_value=SimpleNamespace(name=f"models/{model}", supported_actions=["generateContent"])),
        count_tokens=AsyncMock(return_value=SimpleNamespace(total_tokens=10)),
        generate_content=AsyncMock(return_value=SimpleNamespace(
            text="answer", usage_metadata=SimpleNamespace(prompt_token_count=10, candidates_token_count=2,
                                                       thoughts_token_count=None, total_token_count=12),
        )),
    )
    sdk.messages = SimpleNamespace(
        count_tokens=AsyncMock(return_value=SimpleNamespace(input_tokens=10)),
        create=AsyncMock(return_value=SimpleNamespace(
            content=[SimpleNamespace(type="text", text="answer")],
            usage=SimpleNamespace(input_tokens=10, output_tokens=2, cache_creation_input_tokens=None, cache_read_input_tokens=None),
        )),
    )
    sdk.responses = SimpleNamespace(
        input_tokens=SimpleNamespace(count=AsyncMock(return_value=SimpleNamespace(input_tokens=10))),
        create=AsyncMock(return_value=SimpleNamespace(
            output_text="answer", usage=SimpleNamespace(input_tokens=10, output_tokens=2, total_tokens=12),
        )),
    )

    class Context:
        async def __aenter__(self):
            return sdk

        async def __aexit__(self, *args):
            return None

    context = Context()
    monkeypatch.setattr(adapter, "client", lambda *_: SimpleNamespace(aio=context) if provider == "gemini" else context)
    secrets = Mock()
    secrets.get.return_value = CANARY
    model_gateway = ModelGateway(ModelSelector.load(), secrets, load_limits(), [adapter])
    connection = ModelConnection(provider, "secret://test", "ready")
    assert asyncio.run(model_gateway.verify(connection)).status == "ready"
    result = asyncio.run(model_gateway.generate(
        connection, request(provider=provider), model_gateway.new_budget(), uuid4(),
    ))
    assert result.status == "completed" and result.content == "answer"
    assert result.usage.total_tokens == expected
    if provider == "openai":
        assert sdk.responses.create.await_args.kwargs["store"] is False


@pytest.mark.parametrize("provider", ["openai", "anthropic", "gemini"])
def test_verification_sends_the_supplied_key_through_the_official_sdk(monkeypatch, provider):
    observed = []
    model = next(iter(ModelSelector.load().profiles[provider].models))

    def reply(outgoing):
        observed.append(outgoing)
        if provider == "gemini":
            return httpx.Response(200, json={"name": f"models/{model}"})
        return httpx2.Response(200, json={"id": model, "object": "model", "type": "model"})

    if provider == "openai":
        adapter = OpenAIProvider()
        client = openai.AsyncOpenAI(
            api_key=CANARY, max_retries=0, base_url="https://api.openai.com/v1",
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(reply)),
        )
        expected_header = ("authorization", f"Bearer {CANARY}")
        host = "api.openai.com"
    elif provider == "anthropic":
        adapter = AnthropicProvider()
        client = anthropic.AsyncAnthropic(
            api_key=CANARY, max_retries=0, base_url="https://api.anthropic.com", open_telemetry=False,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(reply)),
        )
        expected_header = ("authorization", f"Bearer {CANARY}")
        host = "api.anthropic.com"
    else:
        adapter = GeminiProvider()
        client = genai.Client(api_key=CANARY, vertexai=False, http_options=google_types.HttpOptions(
            httpx_async_client=httpx.AsyncClient(transport=httpx.MockTransport(reply)),
            base_url="https://generativelanguage.googleapis.com",
        ))
        expected_header = ("x-goog-api-key", CANARY)
        host = "generativelanguage.googleapis.com"

    monkeypatch.setattr(adapter, "client", lambda *_: client)
    asyncio.run(adapter.verify(CANARY, model, 2))
    assert len(observed) == 1
    outgoing = observed[0]
    assert outgoing.url.host == host and outgoing.url.path.endswith(f"/models/{model}")
    assert outgoing.headers[expected_header[0]] == expected_header[1]


def test_aws_stores_only_under_a_generated_name_and_uses_the_arn():
    secrets_client = Mock()
    arn = "arn:aws:secretsmanager:us-east-1:123456789012:secret:tracex/test"
    secrets_client.create_secret.return_value = {"ARN": arn}
    secrets_client.get_secret_value.return_value = {"SecretString": CANARY}
    store = AwsSecretStore(None, "tracex", client=secrets_client)
    assert store.put(CANARY) == arn
    assert secrets_client.create_secret.call_args.kwargs["Name"].startswith("tracex/")
    assert CANARY not in secrets_client.create_secret.call_args.kwargs["Name"]
    assert store.get(arn) == CANARY
    store.delete(arn)
    secrets_client.delete_secret.assert_called_once_with(SecretId=arn, RecoveryWindowInDays=7)


def test_development_adapter_is_disabled_in_production():
    assert create_gateway(ModelSelector.load(), Mock(), load_limits(), development=False).profile("fake") is None


def test_request_hides_prompt_from_repr():
    assert CANARY not in repr(request(messages=[Message(role="user", content=CANARY)]))


def test_openrouter_counts_local_preflight_and_uses_configured_private_route(monkeypatch):
    import json

    observed = []

    def reply(outgoing):
        observed.append(outgoing)
        assert outgoing.headers["Authorization"] == f"Bearer {CANARY}"
        if outgoing.url.path == "/api/v1/key":
            assert outgoing.method == "GET"
            return httpx.Response(200, json={"data": {"is_management_key": False}})
        assert outgoing.url.path == "/api/v1/chat/completions"
        body = json.loads(outgoing.content)
        assert body["model"] == "openai/gpt-5.4-mini" and body["max_completion_tokens"] == 16
        assert body["provider"] == {
            "only": ["openai"], "allow_fallbacks": False, "require_parameters": True,
            "data_collection": "deny", "zdr": True,
        }
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "answer"}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 3, "total_tokens": 13},
        })

    monkeypatch.setattr(OpenRouterProvider, "client", staticmethod(
        lambda key, timeout: httpx.AsyncClient(
            base_url="https://openrouter.ai/api/v1/", timeout=timeout, headers={"Authorization": f"Bearer {key}"},
            transport=httpx.MockTransport(reply),
        )
    ))
    secrets = Mock()
    secrets.get.return_value = CANARY
    model_gateway = create_gateway(ModelSelector.load(), secrets, load_limits(), development=False)
    connection = ModelConnection("openrouter", "secret://test", "ready")

    async def run():
        assert (await model_gateway.verify(connection)).status == "ready"
        too_small = ReviewBudget(1, 100)
        result = await model_gateway.generate(connection, request(provider="openrouter"), too_small, uuid4())
        assert result.error.code == "budget_exceeded"
        assert too_small.usage.requests == 0
        budget = ReviewBudget(1, 1000)
        request_id = uuid4()
        result = await model_gateway.generate(connection, request(provider="openrouter"), budget, request_id)
        assert result.status == "completed" and result.content == "answer"
        assert result.usage.total_tokens == budget.usage.charged_tokens == 13
        assert budget.usage.requests == 1
        result = await model_gateway.generate(connection, request(provider="openrouter"), budget, request_id)
        assert result.error.code == "duplicate_request"

    asyncio.run(run())
    assert len(observed) == 2


@pytest.mark.parametrize(("status", "body", "expected"), [
    (200, {"data": {"is_management_key": True}}, "invalid"),
    (401, {"error": {"message": CANARY}}, "invalid"),
    (429, {"error": {"message": CANARY}}, "rate_limited"),
    (200, {"data": {}}, "malformed_response"),  # 200 without the documented fields is not a valid verification body
])
def test_openrouter_verification_normalizes_failures(monkeypatch, status, body, expected):
    monkeypatch.setattr(OpenRouterProvider, "client", staticmethod(
        lambda key, timeout: httpx.AsyncClient(
            base_url="https://openrouter.ai/api/v1/", transport=httpx.MockTransport(lambda _: httpx.Response(status, json=body)),
        )
    ))
    secrets = Mock()
    secrets.get.return_value = CANARY
    model_gateway = create_gateway(ModelSelector.load(), secrets, load_limits(), development=False)
    connection = ModelConnection("openrouter", "secret://test", "pending_verification")
    assert asyncio.run(model_gateway.verify(connection)).status == expected


def test_verification_retry_uses_provider_delay_and_never_sends_prompts():
    throttled = response_error(429)
    throttled.response.headers["Retry-After"] = "1"
    model_gateway, adapter = gateway(verify=AsyncMock(side_effect=[throttled, None]))
    result = asyncio.run(model_gateway.verify(CONNECTION))
    assert result.status == "ready" and result.error_code is None
    assert result.duration_ms >= 950
    assert adapter.verify.await_count == 2
    assert all(call.args[:2] == (CANARY, "gpt-5.4-mini") for call in adapter.verify.await_args_list)


def test_verification_preserves_rate_limited_if_retry_after_exceeds_deadline():
    throttled = response_error(429)
    throttled.response.headers["Retry-After"] = "120"
    model_gateway, adapter = gateway(verify=AsyncMock(side_effect=throttled))
    result = asyncio.run(model_gateway.verify(CONNECTION))
    assert result.status == "rate_limited" and result.error_code == "rate_limited"
    adapter.verify.assert_awaited_once()


def test_verification_cancels_the_probe_at_the_total_deadline():
    cancelled = []

    async def stalled(*args):
        try:
            await asyncio.sleep(10)
        finally:
            cancelled.append(True)

    model_gateway, adapter = gateway(verify=AsyncMock(side_effect=stalled))
    model_gateway.verification_timeout = 0.05
    result = asyncio.run(model_gateway.verify(CONNECTION))
    assert result.status == "timeout" and result.error_code == "verification_timeout"
    assert cancelled == [True]
    adapter.verify.assert_awaited_once()


def test_verification_distinguishes_bad_response_and_missing_secret_from_authentication_failure():
    model_gateway, adapter = gateway(verify=AsyncMock(side_effect=ValueError(CANARY)))
    malformed = asyncio.run(model_gateway.verify(CONNECTION))
    assert malformed.status == "malformed_response" and CANARY not in malformed.model_dump_json()
    model_gateway.secrets.get.side_effect = KeyError(CANARY)
    unavailable = asyncio.run(model_gateway.verify(CONNECTION))
    assert unavailable.status == "unavailable" and unavailable.error_code == "credential_unavailable"
    adapter.verify.assert_awaited_once()


def test_verification_does_not_treat_model_permission_as_an_invalid_key():
    model_gateway, adapter = gateway(verify=AsyncMock(side_effect=response_error(403)))
    result = asyncio.run(model_gateway.verify(CONNECTION))
    assert result.status == "error" and result.error_code == "verification_failed"
    adapter.verify.assert_awaited_once()


def test_generation_rechecks_readiness_before_each_attempt():
    model_gateway, adapter = gateway()
    model_gateway.is_current_ready = Mock(side_effect=[True, True, False])
    budget = model_gateway.new_budget()
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert result.error.code == "connection_not_ready"
    assert budget.usage.requests == 1
    adapter.generate.assert_not_awaited()
