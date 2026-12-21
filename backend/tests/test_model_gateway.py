"""Model gateway and secret boundary tests with synthetic credentials and SDK responses."""

from __future__ import annotations

import asyncio
import json
from decimal import Decimal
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
from pydantic import ValidationError

from tracex.agents.models import wiring
from tracex.agents.models.budget import ReviewBudget
from tracex.agents.models.gateway import ModelGateway, create_gateway
from tracex.agents.models.providers import (
    AnthropicProvider,
    GeminiProvider,
    ModelNotAvailable,
    OpenAIProvider,
    OpenRouterProvider,
    ProviderOutput,
)
from tracex.agents.models.selector import ModelSelector, ProviderProfile
from tracex.core.limits import load_limits
from tracex.core.model_connections import ModelConnection, ModelUsageRecord
from tracex.core.model_contracts import GenerationRequest, Message, ModelProfile, Usage
from tracex.core.settings import Settings
from tracex.infrastructure.secrets.aws import AwsSecretStore
from tracex.infrastructure.secrets.store import SecretStoreDenied, SecretStoreMissing, SecretStoreUnavailable

CANARY = "synthetic-private-value-654321"
#: One model per provider, taken from the deployment's own catalogue: every request in this file names the model it is
#: for, where it used to name none and let the selector pick the provider's first model (TX-006).
MODELS = {name: next(iter(profile.models)) for name, profile in ModelSelector.load().profiles.items()}
MODEL = MODELS["openai"]
CONNECTION = ModelConnection("openai", "secret://test", "ready", selected_model=MODEL)


def request(**overrides):
    provider = overrides.get("provider", "openai")
    return GenerationRequest.model_validate({
        "provider": provider, "model": MODELS[provider], "messages": [{"role": "user", "content": "test"}],
        "max_output_tokens": 16, **overrides,
    })


def response_error(status, details=CANARY):
    response = httpx2.Response(status, request=httpx2.Request("POST", "https://api.openai.com/v1/responses"))
    return openai.APIStatusError(details, response=response, body={"message": details})


def gateway(*, selector=None, usage_sink=None, **overrides):
    adapter = SimpleNamespace(
        id="openai", remote_token_count=True, verify=AsyncMock(), count_tokens=AsyncMock(return_value=10),
        generate=AsyncMock(return_value=ProviderOutput("answer", Usage(input_tokens=10, output_tokens=5, total_tokens=15))),
    )
    for name, value in overrides.items():
        setattr(adapter, name, value)
    secrets = Mock()
    secrets.get.return_value = CANARY
    return ModelGateway(selector or ModelSelector.load(), secrets, load_limits(), [adapter],
                        usage_sink=usage_sink), adapter


@pytest.mark.parametrize(("status", "expected"), [(401, "invalid"), (429, "rate_limited"), (503, "unavailable"),
                                                   (404, "model_not_available"), (403, "invalid")])
def test_verification_statuses(status, expected):
    model_gateway, adapter = gateway(verify=AsyncMock(side_effect=response_error(status)))
    result = asyncio.run(model_gateway.verify(CONNECTION))
    assert result.status == expected
    assert result.verified_at.tzinfo is not None and result.duration_ms >= 0
    assert result.error_code is not None and CANARY not in result.model_dump_json()
    assert adapter.verify.await_count == (3 if status in {429, 503} else 1)
    assert adapter.verify.await_args.args[0] == CANARY


def test_budget_counts_generations_and_keeps_unknown_usage_reserved():
    model_gateway, adapter = gateway(generate=AsyncMock(return_value=ProviderOutput("answer", Usage())))
    budget = ReviewBudget(3, 26)
    request_id = uuid4()
    first = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, request_id))
    assert first.status == "completed" and first.usage.total_tokens is None
    assert first.charged_tokens == 26
    duplicate = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, request_id))
    assert duplicate.error.code == "duplicate_request"
    over = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert over.error.code == "budget_exceeded"
    # The token-count request spends no call slot: one generation, one call.
    assert budget.usage.calls == 1 and budget.usage.charged_tokens == 26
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
        assert budget.usage.charged_tokens == 11 and budget.usage.calls == 1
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
        assert budget.usage.calls == 1 and budget.usage.charged_tokens == 26
        adapter.generate.assert_awaited_once()

    asyncio.run(run())


def test_retry_is_bounded_and_errors_are_sanitized():
    model_gateway, adapter = gateway(generate=AsyncMock(side_effect=[response_error(429), response_error(401)]))
    budget = model_gateway.new_budget()
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert result.error.code == "invalid"
    assert CANARY not in result.model_dump_json()
    assert adapter.generate.await_count == 2
    # Both failures were definitive rejections: two calls dispatched, no tokens charged for them.
    assert budget.usage.calls == 2 and budget.usage.charged_tokens == 0


def test_transient_rejection_releases_its_reservation_and_the_retry_is_billed_once():
    model_gateway, adapter = gateway(generate=AsyncMock(
        side_effect=[response_error(429), ProviderOutput("answer", Usage(input_tokens=10, output_tokens=5, total_tokens=15))],
    ))
    budget = ReviewBudget(12, 24000)
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert result.status == "completed" and result.charged_tokens == 15
    assert budget.usage.calls == 2 and budget.usage.charged_tokens == 15


def test_unknown_outcome_keeps_its_reservation_and_the_retry_reserves_again():
    records: list[ModelUsageRecord] = []
    model_gateway, adapter = gateway(
        usage_sink=records.append,
        generate=AsyncMock(
            side_effect=[TimeoutError, ProviderOutput("answer", Usage(input_tokens=10, output_tokens=5, total_tokens=15))],
        ),
    )
    budget = ReviewBudget(12, 24000)
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert result.status == "completed"
    # A timeout may still be billed, so its 26-token reservation stays; the successful call adds 15.
    assert budget.usage.calls == 2 and budget.usage.charged_tokens == 41
    # The request reports what the review paid for it, and each dispatched attempt has its own row.
    assert result.charged_tokens == 41
    assert [(record.status, record.error_code, record.charged_tokens) for record in records] == [
        ("error", "timeout", 26), ("completed", None, 15),
    ]


def test_a_call_that_cannot_fit_makes_no_count_request():
    """When the remaining headroom is below the output cap alone, the gateway refuses before counting."""
    model_gateway, adapter = gateway()
    budget = ReviewBudget(12, 15)  # smaller than the 16-token output cap
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert result.error.code == "budget_exceeded"
    adapter.count_tokens.assert_not_awaited()
    adapter.generate.assert_not_awaited()
    assert budget.usage.calls == 0 and budget.usage.charged_tokens == 0


def test_usage_rows_reconcile_with_the_budget():
    """A retried request writes one row per dispatched call, and the rows add up to the budget."""
    records: list[ModelUsageRecord] = []
    model_gateway, adapter = gateway(
        usage_sink=records.append,
        generate=AsyncMock(side_effect=[
            TimeoutError,  # unknown outcome: the reservation stays charged
            response_error(429),  # definitive rejection: released
            ProviderOutput("answer", Usage(input_tokens=10, output_tokens=5, total_tokens=15)),
        ]),
    )
    budget = ReviewBudget(12, 24_000)
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert result.status == "completed"
    assert [(record.status, record.error_code, record.charged_tokens) for record in records] == [
        ("error", "timeout", 26), ("error", "rate_limited", 0), ("completed", None, 15),
    ]
    assert result.charged_tokens == sum(record.charged_tokens for record in records) == 41
    assert budget.usage.charged_tokens == 41
    assert budget.usage.calls == len(records) == 3


def test_failed_logical_request_may_be_retried_with_the_same_id():
    model_gateway, adapter = gateway(generate=AsyncMock(side_effect=[
        response_error(401), ProviderOutput("answer", Usage(input_tokens=10, output_tokens=5, total_tokens=15)),
    ]))
    budget = model_gateway.new_budget()
    request_id = uuid4()
    first = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, request_id))
    assert first.error.code == "invalid"
    retried = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, request_id))
    assert retried.status == "completed"
    assert adapter.generate.await_count == 2


def test_in_flight_duplicate_is_refused_without_touching_the_first_attempt():
    async def run():
        model_gateway, adapter = gateway()
        started = asyncio.Event()
        finish = asyncio.Event()

        async def hold(*args):
            started.set()
            await finish.wait()
            return ProviderOutput("answer", Usage(input_tokens=10, output_tokens=5, total_tokens=15))

        adapter.generate.side_effect = hold
        budget = model_gateway.new_budget()
        request_id = uuid4()
        first = asyncio.create_task(model_gateway.generate(CONNECTION, request(), budget, request_id))
        await started.wait()
        duplicate = await model_gateway.generate(CONNECTION, request(), budget, request_id)
        assert duplicate.error.code == "duplicate_request"
        finish.set()
        assert (await first).status == "completed"
        # The duplicate did not mark the in-flight request failed, so the completed state stands.
        assert (await model_gateway.generate(CONNECTION, request(), budget, request_id)).error.code == "duplicate_request"

    asyncio.run(run())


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


def test_a_request_that_names_no_model_is_an_invalid_request_and_reaches_no_adapter():
    """TX-006's last layer: the selector used to answer with the first model in the provider's profile, so a request
    that named none was sent on a model the caller never chose. The response body alone would not prove the fix - a
    silent pick that failed later for another reason answers the same way - so this asserts the adapter was never
    reached.
    """
    model_gateway, adapter = gateway()
    result = asyncio.run(model_gateway.generate(CONNECTION, request(model=None), model_gateway.new_budget(), uuid4()))
    # The not-awaited assertions come first: without the fix the response is a different shape and this test would fail
    # on an attribute of that shape, naming the wrong cause.
    adapter.generate.assert_not_awaited()
    adapter.count_tokens.assert_not_awaited()
    assert result.error.code == "invalid_request"


def test_a_selector_refuses_a_request_that_names_no_model():
    selector = ModelSelector.load()
    unnamed = GenerationRequest(provider="openai", messages=(Message(role="user", content="review this"),))
    with pytest.raises(ValueError, match="must name the model"):
        selector.select(unnamed)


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


def test_openrouter_catalogue_and_scan_keep_free_routing_at_zero_price(monkeypatch):
    import json

    model = "example/text:free"
    architecture = {"input_modalities": ["text"], "output_modalities": ["text"]}

    def reply(outgoing):
        assert outgoing.headers["Authorization"] == f"Bearer {CANARY}"
        if outgoing.url.path == "/api/v1/models":
            assert outgoing.url.params["zdr"] == "true"
            return httpx.Response(200, json={"data": [
                {"id": model, "architecture": architecture, "pricing": {"prompt": "0", "completion": "0"}},
                {"id": "example/unknown-cost", "architecture": architecture},
                {"id": "example/image", "architecture": {**architecture, "output_modalities": ["image"]}},
            ]})
        body = json.loads(outgoing.content)
        assert body["model"] == model
        assert body["provider"]["max_price"] == {"prompt": 0, "completion": 0, "request": 0}
        assert body["provider"]["zdr"] is True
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
    gateway = create_gateway(ModelSelector.load(), secrets, load_limits(), development=False)

    async def run():
        found = await gateway.catalogue(ModelConnection("openrouter", "secret://test", "ready"))
        assert set(found) == {model, "example/unknown-cost"}
        assert found[model].free and not found["example/unknown-cost"].free
        connection = ModelConnection("openrouter", "secret://test", "ready", selected_model=model, selected_profile=found[model])
        result = await gateway.generate(connection, request(provider="openrouter", model=model), ReviewBudget(1, 1000), uuid4())
        assert result.status == "completed"

    asyncio.run(run())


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
        assert too_small.usage.calls == 0
        budget = ReviewBudget(1, 1000)
        request_id = uuid4()
        result = await model_gateway.generate(connection, request(provider="openrouter"), budget, request_id)
        assert result.status == "completed" and result.content == "answer"
        assert result.usage.total_tokens == budget.usage.charged_tokens == 13
        assert budget.usage.calls == 1
        result = await model_gateway.generate(connection, request(provider="openrouter"), budget, request_id)
        assert result.error.code == "duplicate_request"

    asyncio.run(run())
    assert len(observed) == 2


def test_zero_data_retention_is_required_unless_a_check_turns_it_off(monkeypatch):
    """Production requires ZDR; only an explicitly constructed adapter leaves it out, which nothing in the app does."""
    bodies: list[dict] = []

    def reply(outgoing):
        bodies.append(json.loads(outgoing.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "answer"}}],
                                         "usage": {"prompt_tokens": 10, "completion_tokens": 3, "total_tokens": 13}})

    monkeypatch.setattr(OpenRouterProvider, "client", staticmethod(
        lambda key, timeout: httpx.AsyncClient(
            base_url="https://openrouter.ai/api/v1/", timeout=timeout, transport=httpx.MockTransport(reply),
        )
    ))
    assert OpenRouterProvider().require_zero_data_retention is True
    secrets = Mock()
    secrets.get.return_value = CANARY
    relaxed = ModelGateway(ModelSelector.load(), secrets, load_limits(),
                           [OpenRouterProvider(require_zero_data_retention=False)])
    connection = ModelConnection("openrouter", "secret://test", "ready")
    result = asyncio.run(relaxed.generate(connection, request(provider="openrouter"), relaxed.new_budget(), uuid4()))
    assert result.status == "completed", (result.error, bodies)
    assert bodies[0]["provider"] == {"only": ["openai"], "allow_fallbacks": False, "require_parameters": True}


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
    # A deadline the probe can reach its first await inside. The property under test is that the probe is cancelled when
    # the deadline passes, not that it is cancelled within a fiftieth of a second: at 0.05 s a loaded runner cancelled the
    # task before its first step, so the coroutine never entered its try and the finally that records the cancellation
    # never ran, and the case failed on a scheduler delay rather than on anything the gateway did.
    model_gateway.verification_timeout = 1.0
    result = asyncio.run(model_gateway.verify(CONNECTION))
    assert result.status == "timeout" and result.error_code == "verification_timeout"
    assert cancelled == [True]
    adapter.verify.assert_awaited_once()


def test_verification_distinguishes_bad_response_and_missing_secret_from_authentication_failure():
    model_gateway, adapter = gateway(verify=AsyncMock(side_effect=ValueError(CANARY)))
    malformed = asyncio.run(model_gateway.verify(CONNECTION))
    assert malformed.status == "malformed_response" and CANARY not in malformed.model_dump_json()
    model_gateway.secrets.get.side_effect = SecretStoreMissing(CANARY)
    unavailable = asyncio.run(model_gateway.verify(CONNECTION))
    assert unavailable.status == "unavailable" and unavailable.error_code == "credential_unavailable"
    adapter.verify.assert_awaited_once()


def test_verification_tells_a_missing_secret_from_a_store_that_did_not_answer():
    """A gone secret has to be replaced; a store that did not answer is nothing to do with the key (D2)."""
    model_gateway, adapter = gateway()
    model_gateway.secrets.get.side_effect = SecretStoreMissing(CANARY)
    missing = asyncio.run(model_gateway.verify(CONNECTION))
    assert (missing.status, missing.error_code) == ("unavailable", "credential_unavailable")
    assert "Replace the key" in missing.message and "later" not in missing.message
    for failure in (SecretStoreUnavailable("store down"), OSError("connection reset")):
        model_gateway.secrets.get.side_effect = failure
        outage = asyncio.run(model_gateway.verify(CONNECTION))
        assert (outage.status, outage.error_code) == ("unavailable", None)
        assert "Try again later" in outage.message and "down" not in outage.model_dump_json()
    adapter.verify.assert_not_awaited()
    assert CANARY not in missing.model_dump_json()


def test_an_unclassified_fault_reading_the_store_is_not_a_failed_verification():
    """Nothing reached the provider, so verification_failed would claim a verification that never ran."""
    model_gateway, adapter = gateway()
    model_gateway.secrets.get.side_effect = RuntimeError(CANARY)
    answer = asyncio.run(model_gateway.verify(CONNECTION))
    assert (answer.status, answer.error_code) == ("unavailable", None)
    assert "Try again later" in answer.message
    adapter.verify.assert_not_awaited()
    assert CANARY not in answer.model_dump_json()


def test_a_store_that_refuses_the_deployment_is_not_answered_as_a_retry():
    """A refused permission is permanent: no retry grants it, nothing is wrong with the key, and it is no outage."""
    model_gateway, adapter = gateway()
    model_gateway.secrets.get.side_effect = SecretStoreDenied()
    refused = asyncio.run(model_gateway.verify(CONNECTION))
    assert (refused.status, refused.error_code) == ("error", "secret_store_denied")
    assert "permission" in refused.message and "later" not in refused.message
    adapter.verify.assert_not_awaited()
    generated = asyncio.run(model_gateway.generate(CONNECTION, request(), model_gateway.new_budget(), uuid4()))
    assert (generated.status, generated.error.code, generated.error.retryable) == (
        "error", "secret_store_denied", False)
    assert generated.fallback is None


def test_verification_does_not_treat_model_permission_as_an_invalid_key():
    # Only a model lookup can tell these apart, so the adapter raises ModelNotAvailable rather than
    # leaving the gateway to read a bare 403. The real per-adapter lookups are covered in
    # tests/test_d2_verification.py.
    model_gateway, adapter = gateway(verify=AsyncMock(side_effect=ModelNotAvailable()))
    result = asyncio.run(model_gateway.verify(CONNECTION))
    assert result.status == "model_not_available" and result.error_code == "model_not_available"
    assert "cannot use the configured model" in result.message
    adapter.verify.assert_awaited_once()


def test_missing_model_during_verification_is_model_not_available():
    model_gateway, adapter = gateway(verify=AsyncMock(side_effect=response_error(404)))
    result = asyncio.run(model_gateway.verify(CONNECTION))
    assert result.status == "model_not_available" and result.error_code == "model_not_available"


def test_missing_model_during_generation_is_model_not_available():
    model_gateway, adapter = gateway(generate=AsyncMock(side_effect=response_error(404)))
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), model_gateway.new_budget(), uuid4()))
    assert result.error.code == "model_not_available"


def test_a_failing_readiness_policy_answers_instead_of_escaping():
    """The policy is application code: a failure in it becomes an error response, not an exception out of generate.

    The first two calls are the ones before the token count, which already handled this; the third is the
    per-attempt recheck inside the retry loop, which is the call this test is about.
    """
    model_gateway, adapter = gateway()
    model_gateway.is_current_ready = Mock(side_effect=[True, True, RuntimeError("policy bug")])
    budget = model_gateway.new_budget()
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert result.error.code == "connection_not_ready"
    assert result.fallback is None
    assert budget.usage.calls == 0
    assert model_gateway.is_current_ready.call_count == 3
    adapter.generate.assert_not_awaited()


def test_generation_rechecks_readiness_before_each_attempt():
    model_gateway, adapter = gateway()
    model_gateway.is_current_ready = Mock(side_effect=[True, True, False])
    budget = model_gateway.new_budget()
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert result.error.code == "connection_not_ready"
    assert budget.usage.calls == 0
    adapter.generate.assert_not_awaited()


# --- D3: what a review really gets ---------------------------------------------------------------

def test_a_4000_token_prompt_review_gets_four_generations_not_twelve():
    """The ceiling at realistic prompt sizes, with the token budget binding before the call limit."""
    model_gateway, adapter = gateway(
        count_tokens=AsyncMock(return_value=4000),
        generate=AsyncMock(return_value=ProviderOutput("answer", Usage(input_tokens=4000, output_tokens=500, total_tokens=4500))),
    )
    budget = model_gateway.new_budget()  # 12 calls / 24,000 tokens
    outcomes = [asyncio.run(model_gateway.generate(CONNECTION, request(max_output_tokens=2048), budget, uuid4()))
                for _ in range(6)]
    assert [outcome.status for outcome in outcomes] == ["completed"] * 4 + ["error"] * 2
    assert [outcome.error.code if outcome.error else None for outcome in outcomes[4:]] == ["budget_exceeded"] * 2
    assert adapter.generate.await_count == 4
    assert budget.usage.calls == 4 and budget.usage.charged_tokens == 18000


def test_small_prompts_are_limited_by_the_call_count():
    model_gateway, adapter = gateway()
    budget = model_gateway.new_budget()
    outcomes = [asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4())) for _ in range(13)]
    assert [outcome.status for outcome in outcomes[:12]] == ["completed"] * 12
    assert outcomes[12].error.code == "budget_exceeded"
    assert budget.usage.calls == 12 and budget.usage.charged_tokens == 180
    assert adapter.generate.await_count == 12


def test_usage_is_recorded_for_every_call_without_prompts_or_credentials():
    records: list[ModelUsageRecord] = []
    model_gateway, adapter = gateway(
        usage_sink=records.append,
        generate=AsyncMock(side_effect=[response_error(401),
                                        ProviderOutput("answer", Usage(input_tokens=10, output_tokens=5, total_tokens=15))]),
    )
    budget = model_gateway.new_budget()
    asyncio.run(model_gateway.generate(CONNECTION, request(messages=[Message(role="user", content=CANARY)]), budget, uuid4()))
    asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert [(record.status, record.error_code) for record in records] == [("error", "invalid"), ("completed", None)]
    assert records[1].input_tokens == 10 and records[1].output_tokens == 5
    assert records[1].charged_tokens == 15 and records[0].charged_tokens == 0
    # The committed catalogue prices this model, and 10 in / 5 out is far below the fourth decimal the database keeps.
    assert records[1].cost == Decimal("0.0000")
    assert CANARY not in repr(records)

    # A refused duplicate never reached the provider, so it adds no row.
    adapter.generate.side_effect = None
    adapter.generate.return_value = ProviderOutput("answer", Usage(input_tokens=10, output_tokens=5, total_tokens=15))
    request_id = uuid4()
    asyncio.run(model_gateway.generate(CONNECTION, request(), budget, request_id))
    asyncio.run(model_gateway.generate(CONNECTION, request(), budget, request_id))
    assert len(records) == 3


def test_a_failing_usage_sink_does_not_fail_the_generation(caplog):
    def broken(record):
        raise RuntimeError("database down")

    model_gateway, adapter = gateway(usage_sink=broken)
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), model_gateway.new_budget(), uuid4()))
    assert result.status == "completed"
    assert "could not be recorded" in caplog.text


def test_cost_is_recorded_when_the_model_profile_carries_prices():
    priced = ModelSelector({"openai": ProviderProfile(models={"gpt-5.4-mini": ModelProfile(
        max_output_tokens=2048, timeout_seconds=30, allow_temperature=False,
        input_cost_per_million_tokens=Decimal("0.15"), output_cost_per_million_tokens=Decimal("0.60"),
    )})})
    records: list[ModelUsageRecord] = []
    model_gateway, adapter = gateway(
        selector=priced, usage_sink=records.append,
        count_tokens=AsyncMock(return_value=1_000_000),
        generate=AsyncMock(return_value=ProviderOutput(
            "answer", Usage(input_tokens=1_000_000, output_tokens=1_000, total_tokens=1_001_000),
        )),
    )
    budget = ReviewBudget(12, 24_000_000)
    result = asyncio.run(model_gateway.generate(CONNECTION, request(max_output_tokens=2048), budget, uuid4()))
    assert result.status == "completed"
    # 1,000,000 input tokens at $0.15/M plus 1,000 output tokens at $0.60/M.
    assert result.cost == Decimal("0.1506")
    assert records[0].cost == Decimal("0.1506")
    assert budget.usage.cost == Decimal("0.1506")


def test_the_committed_catalogue_prices_every_real_provider_model():
    """Every model a scan can dispatch is priced, so a review's cost is recorded rather than always NULL."""
    selector = ModelSelector.load()
    for provider in ("openai", "anthropic", "gemini", "openrouter"):
        for model, profile in selector.profiles[provider].models.items():
            assert profile.input_cost_per_million_tokens is not None, f"{provider}/{model} has no input price"
            assert profile.output_cost_per_million_tokens is not None, f"{provider}/{model} has no output price"
    # The development provider spends nothing, so it carries no prices and records no cost.
    assert all(profile.input_cost_per_million_tokens is None
               for profile in selector.profiles["fake"].models.values())


def test_a_swapped_price_changes_what_a_call_costs():
    """The catalogue's own rates, read through ``cost_for``: a model priced the wrong way round fails here.

    The test above proves every model has prices. This one proves the two are charged for what they name: a rate
    entered in the other column would still pass a presence check and would record every call's cost wrongly.
    """
    selector = ModelSelector.load()
    expected = {
        ("openai", "gpt-5.4-mini"): (Decimal("0.75"), Decimal("4.50")),
        ("anthropic", "claude-haiku-5-5"): (Decimal("0.10"), Decimal("0.50")),
        ("gemini", "gemini-3.5-flash-lite"): (Decimal("0.30"), Decimal("2.50")),
        ("openrouter", "openai/gpt-5.4-mini"): (Decimal("0.75"), Decimal("4.50")),
    }
    for (provider, model), (price_in, price_out) in expected.items():
        profile = selector.profiles[provider].models[model]
        assert (profile.input_cost_per_million_tokens, profile.output_cost_per_million_tokens) == (price_in, price_out)
        # A million tokens each way costs the sum of the two rates, and each rate is charged for its own side only.
        assert profile.cost_for(1_000_000, 1_000_000) == price_in + price_out
        assert profile.cost_for(1_000_000, 0) == price_in
        assert profile.cost_for(0, 1_000_000) == price_out
        # The same model with the two rates the other way round costs something different, so a swap cannot pass.
        swapped = profile.model_copy(update={"input_cost_per_million_tokens": price_out,
                                             "output_cost_per_million_tokens": price_in})
        assert swapped.cost_for(1_000_000, 0) != profile.cost_for(1_000_000, 0)
        assert swapped.cost_for(0, 1_000_000) != profile.cost_for(0, 1_000_000)


def test_model_profile_prices_must_be_set_in_pairs():
    with pytest.raises(ValueError):
        ModelProfile(max_output_tokens=16, timeout_seconds=1, input_cost_per_million_tokens=Decimal("1"))


def test_an_outer_cancellation_records_the_dispatched_call_and_allows_a_retry():
    """``asyncio.wait_for``, a task group or shutdown cancels the coroutine, not the cancel Event.

    The call had already gone out, so its reservation stays charged and its row is written with status
    cancelled; the request is marked failed, so a retry with the same stable id is accepted instead of
    answering ``duplicate_request`` forever. The cancellation itself continues to the caller.
    """
    records: list[ModelUsageRecord] = []
    started = asyncio.Event()

    async def stalled(*args):
        started.set()
        await asyncio.Event().wait()

    model_gateway, adapter = gateway(generate=AsyncMock(side_effect=stalled), usage_sink=records.append)
    budget = model_gateway.new_budget()
    request_id = uuid4()

    async def cancelled_from_outside():
        task = asyncio.create_task(model_gateway.generate(CONNECTION, request(), budget, request_id))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cancelled_from_outside())
    assert (budget.usage.calls, budget.usage.charged_tokens) == (1, 26)
    assert [(record.status, record.error_code, record.charged_tokens) for record in records] == [
        ("cancelled", "cancelled", 26)
    ]

    adapter.generate = AsyncMock(return_value=ProviderOutput(
        "answer", Usage(input_tokens=10, output_tokens=5, total_tokens=15),
    ))
    retried = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, request_id))
    assert retried.status == "completed"
    assert len(records) == 2 and records[1].status == "completed"


def test_a_cancel_that_lands_between_the_reservation_and_the_call_books_no_call():
    """A cancel Event set after the loop-top check but before the call went out is not a dispatched call.

    Nothing reached the provider, so the call slot and the tokens go back and no usage row is written:
    the budget counted no call and there is nothing to account for.
    """
    records: list[ModelUsageRecord] = []
    cancelled = asyncio.Event()

    class CancelOnReserve(ReviewBudget):
        def try_reserve(self, tokens, request_id=None):  # type: ignore[no-untyped-def]
            reservation = super().try_reserve(tokens, request_id)
            cancelled.set()
            return reservation

    model_gateway, adapter = gateway(usage_sink=records.append)
    budget = CancelOnReserve(12, 24_000)
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4(), cancelled))
    assert result.status == "cancelled" and result.error.code == "cancelled"
    assert adapter.generate.await_count == 0
    assert (budget.usage.calls, budget.usage.charged_tokens) == (0, 0)
    assert records == []


def test_an_unexpected_fault_after_the_reservation_leaves_the_request_retryable():
    """Only a cancellation was handled; any other fault after begin() must not leave the request in flight.

    ``_complete`` is effectively total, so this is a guard rather than a reachable path today: it pins that
    the request is marked failed before an unexpected exception escapes, so a retry with the same id runs
    instead of answering ``duplicate_request``.
    """
    records: list[ModelUsageRecord] = []
    model_gateway, adapter = gateway(usage_sink=records.append)
    budget = model_gateway.new_budget()
    request_id = uuid4()

    def boom(*args, **kwargs):
        raise RuntimeError("accounting bug")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("tracex.agents.models.gateway._complete", boom)
        with pytest.raises(RuntimeError):
            asyncio.run(model_gateway.generate(CONNECTION, request(), budget, request_id))
    # The call went out, so its slot stays spent and its row is written; the request is retryable again.
    assert budget.usage.calls == 1
    assert [(record.status, record.error_code, record.charged_tokens) for record in records] == [
        ("error", None, 26)
    ]
    assert records[0].charged_tokens == budget.usage.charged_tokens
    retried = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, request_id))
    assert retried.status == "completed"


def test_aws_treats_a_secret_awaiting_deletion_as_missing_and_an_outage_as_retryable():
    """AWS answers InvalidRequestException for a secret scheduled for deletion: permanent, not an outage."""
    from botocore.exceptions import ClientError

    arn = "arn:aws:secretsmanager:us-east-1:123456789012:secret:tracex/test"
    secrets_client = Mock()
    store = AwsSecretStore(None, "tracex", client=secrets_client)
    secrets_client.get_secret_value.side_effect = ClientError(
        {"Error": {"Code": "InvalidRequestException", "Message": "scheduled for deletion"}}, "GetSecretValue",
    )
    with pytest.raises(SecretStoreMissing):
        store.get(arn)
    secrets_client.get_secret_value.side_effect = ClientError(
        {"Error": {"Code": "ThrottlingException", "Message": "slow down"}}, "GetSecretValue",
    )
    with pytest.raises(SecretStoreUnavailable):
        store.get(arn)


def test_a_dispatched_call_that_dies_before_its_row_still_writes_one():
    """A BaseException from the adapter is not an answer, but the call went out, so it keeps a row.

    Only the cancellation handler noted the in-flight attempt, so a fault that escaped any other way kept
    the charge and the slot and wrote no row, which made the claim that a review's rows add up to what the
    budget charged false. The row says the outcome is unknown: status ``error`` with no safe code.
    """
    records: list[ModelUsageRecord] = []
    model_gateway, adapter = gateway(generate=AsyncMock(side_effect=SystemExit(1)), usage_sink=records.append)
    budget = model_gateway.new_budget()
    request_id = uuid4()

    with pytest.raises(SystemExit):
        asyncio.run(model_gateway.generate(CONNECTION, request(), budget, request_id))
    assert (budget.usage.calls, budget.usage.charged_tokens) == (1, 26)
    assert [(record.status, record.error_code, record.charged_tokens) for record in records] == [
        ("error", None, 26)
    ]

    adapter.generate = AsyncMock(return_value=ProviderOutput(
        "answer", Usage(input_tokens=10, output_tokens=5, total_tokens=15),
    ))
    retried = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, request_id))
    assert retried.status == "completed" and len(records) == 2


def test_a_fault_between_the_reservation_and_the_call_gives_the_slot_back():
    """A BaseException that lands after reserve() but before the call went out leaves nothing charged.

    The window is real: the reservation exists before `_run` starts the call, so a KeyboardInterrupt or a
    fault in `_run`'s own setup escapes with the slot and the tokens held. Nothing reached the provider, so
    both go back and no usage row is written, and the request stays retryable.
    """
    from tracex.agents.models import gateway as gateway_module

    records: list[ModelUsageRecord] = []
    model_gateway, adapter = gateway(usage_sink=records.append)
    budget = model_gateway.new_budget()
    request_id = uuid4()
    real_run = gateway_module._run

    async def die_before_dispatch(operation, deadline, cancelled):
        if getattr(operation, "__qualname__", "").endswith(".<locals>.call"):
            raise KeyboardInterrupt
        return await real_run(operation, deadline, cancelled)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(gateway_module, "_run", die_before_dispatch)
        with pytest.raises(KeyboardInterrupt):
            asyncio.run(model_gateway.generate(CONNECTION, request(), budget, request_id))
    assert (budget.usage.calls, budget.usage.charged_tokens) == (0, 0)
    assert records == [] and adapter.generate.await_count == 0

    retried = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, request_id))
    assert retried.status == "completed"


# --- The development-only no-ZDR test path (B7 real-model journey) ---------------------------------------------
#
# A free OpenRouter endpoint cannot satisfy the zero-data-retention requirement, so the journey can only be driven
# with the requirement off. The switch that does it is a test switch: off by default, refused outside development,
# and confined to the one place that builds a gateway for the journey.

FREE_MODEL = "nvidia/nemotron-3-ultra-550b-a55b:free"
FREE_UPSTREAM = "Nvidia"
PAID_MODEL = "openai/gpt-5.4-mini"


def test_the_no_zdr_test_switch_is_off_by_default():
    """Nothing set means the shipped policy: the flag is off, the gateway requires ZDR, and the catalogue is untouched."""
    settings = Settings()
    assert settings.e2e_allow_no_zdr is False
    gateway = wiring.build_gateway(Mock(), settings, load_limits(), secrets=Mock())
    assert gateway.providers["openrouter"].require_zero_data_retention is True
    assert gateway.selector.profiles["openrouter"] == ModelSelector.load().profiles["openrouter"]


def test_a_gateway_built_without_naming_the_switch_still_requires_zero_data_retention():
    """The parameter defaults to the shipped policy, so a caller that has never heard of the switch keeps it."""
    gateway = create_gateway(ModelSelector.load(), Mock(), load_limits(), development=True)
    assert gateway.providers["openrouter"].require_zero_data_retention is True


@pytest.mark.parametrize("environment", ["production", "staging", "test"])
def test_the_no_zdr_test_switch_is_refused_outside_development(environment):
    """Refused at settings construction, which is startup: the deployment hears about it instead of quietly losing ZDR."""
    with pytest.raises(ValidationError) as refused:
        Settings(environment=environment, e2e_allow_no_zdr=True,
                 e2e_openrouter_model=FREE_MODEL, e2e_openrouter_upstream=FREE_UPSTREAM)
    assert "refused outside development" in str(refused.value)


def test_the_no_zdr_test_switch_is_refused_when_it_arrives_from_the_environment(monkeypatch: pytest.MonkeyPatch):
    """The refusal is on the setting, not on how a test happened to pass it: an exported flag fails the same way."""
    monkeypatch.setenv("TRACEX_ENVIRONMENT", "production")
    monkeypatch.setenv("TRACEX_E2E_ALLOW_NO_ZDR", "true")
    monkeypatch.setenv("TRACEX_E2E_OPENROUTER_MODEL", FREE_MODEL)
    monkeypatch.setenv("TRACEX_E2E_OPENROUTER_UPSTREAM", FREE_UPSTREAM)
    with pytest.raises(ValidationError) as refused:
        Settings()
    assert "refused outside development" in str(refused.value)


@pytest.mark.parametrize(("model", "upstream", "missing"), [
    ("", FREE_UPSTREAM, "TRACEX_E2E_OPENROUTER_MODEL"),
    (FREE_MODEL, "", "TRACEX_E2E_OPENROUTER_UPSTREAM"),
])
def test_the_no_zdr_test_switch_is_refused_without_a_model_to_use(model, upstream, missing):
    """A switch with no free model behind it would relax the policy and still dispatch to the paid entry."""
    with pytest.raises(ValidationError) as refused:
        Settings(environment="development", e2e_allow_no_zdr=True,
                 e2e_openrouter_model=model, e2e_openrouter_upstream=upstream)
    assert missing in str(refused.value)


def test_the_no_zdr_test_switch_is_honoured_in_development():
    """Development with the flag set is the one path that reaches the free model without the requirement."""
    settings = Settings(environment="development", e2e_allow_no_zdr=True,
                        e2e_openrouter_model=FREE_MODEL, e2e_openrouter_upstream=FREE_UPSTREAM)
    gateway = wiring.build_gateway(Mock(), settings, load_limits(), secrets=Mock())
    assert gateway.providers["openrouter"].require_zero_data_retention is False
    profile = gateway.profile("openrouter")
    assert profile is not None and list(profile.models) == [FREE_MODEL]
    free = profile.models[FREE_MODEL]
    assert free.openrouter_upstream == FREE_UPSTREAM
    # a free endpoint is left unpriced, so no cost is recorded for a call that was not charged
    assert (free.input_cost_per_million_tokens, free.output_cost_per_million_tokens) == (None, None)
    # and the switch reaches OpenRouter only: every other provider keeps the catalogue it shipped with
    assert {name: gateway.selector.profiles[name] for name in gateway.selector.profiles if name != "openrouter"} == {
        name: profile for name, profile in ModelSelector.load().profiles.items() if name != "openrouter"}


def test_the_free_entry_carries_its_own_ceiling_and_the_catalogue_keeps_its_own():
    """The free entry used to inherit the paid entry's 30-second deadline, which was chosen for a different model: a
    reasoning model on a shared free pool spends the whole ceiling thinking, the call times out, and the run records an
    outage. The free entry has its own ceiling now. If the override in ``wiring._selector`` goes away, the free entry
    falls back to the catalogue's 30 seconds and this test fails."""
    settings = Settings(environment="development", e2e_allow_no_zdr=True,
                        e2e_openrouter_model=FREE_MODEL, e2e_openrouter_upstream=FREE_UPSTREAM)
    gateway = wiring.build_gateway(Mock(), settings, load_limits(), secrets=Mock())
    free = gateway.profile("openrouter").models[FREE_MODEL]
    assert free.timeout_seconds == settings.e2e_openrouter_timeout_seconds == 60
    # The catalogue is untouched: the paid entry keeps the ceiling it shipped with.
    paid = ModelSelector.load().profiles["openrouter"].models
    assert {name: profile.timeout_seconds for name, profile in paid.items()} == {PAID_MODEL: 30}


def test_the_free_entry_carries_the_ceiling_it_is_given_not_the_catalogue_one():
    """The override is read, not coincidentally equal to the default: a different value reaches the free entry alone."""
    settings = Settings(environment="development", e2e_allow_no_zdr=True, e2e_openrouter_model=FREE_MODEL,
                        e2e_openrouter_upstream=FREE_UPSTREAM, e2e_openrouter_timeout_seconds=45)
    gateway = wiring.build_gateway(Mock(), settings, load_limits(), secrets=Mock())
    assert gateway.profile("openrouter").models[FREE_MODEL].timeout_seconds == 45
    assert ModelSelector.load().profiles["openrouter"].models[PAID_MODEL].timeout_seconds == 30


@pytest.mark.parametrize("value", [0, -1, 121])
def test_the_free_entry_ceiling_refuses_a_value_outside_its_bounds(value):
    """The field is bounded, so a typo cannot set a deadline no call could meet or one longer than the tool allows."""
    with pytest.raises(ValidationError):
        Settings(environment="development", e2e_allow_no_zdr=True, e2e_openrouter_model=FREE_MODEL,
                 e2e_openrouter_upstream=FREE_UPSTREAM, e2e_openrouter_timeout_seconds=value)


def test_the_free_entry_ceiling_accepts_the_top_of_its_range():
    settings = Settings(environment="development", e2e_allow_no_zdr=True, e2e_openrouter_model=FREE_MODEL,
                        e2e_openrouter_upstream=FREE_UPSTREAM, e2e_openrouter_timeout_seconds=120)
    assert settings.e2e_openrouter_timeout_seconds == 120


def test_the_free_entry_ceiling_reaches_the_gateway_from_the_environment(monkeypatch: pytest.MonkeyPatch):
    """The live journey sets this variable, so the path from the environment to the free entry's deadline is pinned."""
    monkeypatch.setenv("TRACEX_ENVIRONMENT", "development")
    monkeypatch.setenv("TRACEX_E2E_ALLOW_NO_ZDR", "true")
    monkeypatch.setenv("TRACEX_E2E_OPENROUTER_MODEL", FREE_MODEL)
    monkeypatch.setenv("TRACEX_E2E_OPENROUTER_UPSTREAM", FREE_UPSTREAM)
    monkeypatch.setenv("TRACEX_E2E_OPENROUTER_TIMEOUT_SECONDS", "45")
    gateway = wiring.build_gateway(Mock(), Settings(), load_limits(), secrets=Mock())
    assert gateway.profile("openrouter").models[FREE_MODEL].timeout_seconds == 45
