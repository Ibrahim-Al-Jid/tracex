"""Optional real-provider tests for the model gateway (D1/D2/D3).

They run only when a provider key is supplied in the local environment, for example

    TRACEX_TEST_OPENAI_API_KEY=... python -m pytest tests/test_model_gateway_live.py

Nothing here is committed with a credential, and the default test run skips every case. These are
the tests that prove the adapters against real provider behaviour; the mocked suites prove the
mapping and the accounting.

Two settings exist for a live check that has to use a free endpoint, and neither is read by the
application:

* ``TRACEX_TEST_OPENROUTER_MODEL`` (with ``TRACEX_TEST_OPENROUTER_UPSTREAM``) names a model the
  committed catalogue does not carry, so a free OpenRouter endpoint can be exercised without
  changing the deployment's catalogue;
* ``TRACEX_TEST_ALLOW_NO_ZDR=1`` builds the OpenRouter adapter without the Zero Data Retention
  requirement, which a free endpoint cannot meet: it answers 404 "No endpoints found matching your
  data policy". Everywhere else the requirement stays on, so a run with this set proves the
  credential and the adapter, not the policy the product ships with.
"""

from __future__ import annotations

import asyncio
import os
from unittest.mock import Mock
from uuid import uuid4

import pytest

from tracex.core.limits import load_limits
from tracex.intelligence.models.contracts import GenerationRequest
from tracex.intelligence.models.gateway import (
    ModelConnection,
    ModelGateway,
    ModelUsageRecord,
    create_gateway,
)
from tracex.intelligence.models.providers import (
    AnthropicProvider,
    GeminiProvider,
    OpenAIProvider,
    OpenRouterProvider,
)
from tracex.intelligence.models.selector import ModelSelector, ProviderProfile

KEY_ENV = {
    "openai": "TRACEX_TEST_OPENAI_API_KEY",
    "anthropic": "TRACEX_TEST_ANTHROPIC_API_KEY",
    "gemini": "TRACEX_TEST_GEMINI_API_KEY",
    "openrouter": "TRACEX_TEST_OPENROUTER_API_KEY",
}


def _key(provider: str) -> str:
    key = os.environ.get(KEY_ENV[provider])
    if not key:
        pytest.skip(f"{KEY_ENV[provider]} is not set")
    return key


#: A live check may name a model the committed catalogue does not carry, which is how a free OpenRouter endpoint is
#: exercised without changing the deployment's catalogue: the model id, and the upstream it must route to.
LIVE_MODEL_ENV = {"openrouter": ("TRACEX_TEST_OPENROUTER_MODEL", "TRACEX_TEST_OPENROUTER_UPSTREAM")}


def _selector(provider: str) -> ModelSelector:
    selector = ModelSelector.load()
    model_env, upstream_env = LIVE_MODEL_ENV.get(provider, ("", ""))
    model = os.environ.get(model_env, "")
    if not model:
        return selector
    base = next(iter(selector.profiles[provider].models.values()))
    profiles = dict(selector.profiles)
    profiles[provider] = ProviderProfile(models={model: base.model_copy(update={
        "openrouter_upstream": os.environ.get(upstream_env, "") or base.openrouter_upstream,
    })})
    return ModelSelector(profiles)


def _gateway(provider: str, key: str, records: list[ModelUsageRecord] | None = None):
    secrets = Mock()
    secrets.get.return_value = key
    sink = records.append if records is not None else None
    if os.environ.get("TRACEX_TEST_ALLOW_NO_ZDR") == "1":
        # Test only, and off by default: a free OpenRouter endpoint is not zero-data-retention and answers 404 to a
        # request that requires it. The application always builds this adapter with the requirement on.
        return ModelGateway(_selector(provider), secrets, load_limits(), [
            OpenAIProvider(), AnthropicProvider(), GeminiProvider(),
            OpenRouterProvider(require_zero_data_retention=False),
        ], usage_sink=sink)
    return create_gateway(_selector(provider), secrets, load_limits(), development=False, usage_sink=sink)


def _prompt(provider: str, **overrides) -> GenerationRequest:
    return GenerationRequest.model_validate({
        "provider": provider,
        "messages": [{"role": "user", "content": "Reply with the single word: ok"}],
        "max_output_tokens": 16, **overrides,
    })


@pytest.mark.parametrize("provider", sorted(KEY_ENV))
def test_live_credential_verification(provider: str) -> None:
    key = _key(provider)
    result = asyncio.run(_gateway(provider, key).verify(ModelConnection(provider, "secret://test", "pending_verification")))
    assert key not in result.model_dump_json() and "secret://" not in result.model_dump_json()
    assert result.status == "ready", f"{provider} verification returned {result.status}: {result.message}"


@pytest.mark.parametrize("provider", sorted(KEY_ENV))
def test_live_generation_is_bounded_and_recorded(provider: str) -> None:
    key = _key(provider)
    records: list[ModelUsageRecord] = []
    model_gateway = _gateway(provider, key, records)
    budget = model_gateway.new_budget()
    request_id = uuid4()
    result = asyncio.run(model_gateway.generate(
        ModelConnection(provider, "secret://test", "ready"), _prompt(provider), budget, request_id,
    ))
    assert key not in result.model_dump_json()
    assert result.status == "completed", f"{provider} generation returned {result.status}: {result.error}"
    assert result.content and result.content.strip()
    assert result.usage.total_tokens is not None and result.usage.total_tokens > 0
    assert result.charged_tokens <= budget.usage.charged_tokens <= budget.token_limit
    assert budget.usage.calls == 1
    assert [(record.request_id, record.status) for record in records] == [(request_id, "completed")]
    assert records[0].input_tokens is not None and records[0].output_tokens is not None


@pytest.mark.parametrize("provider", sorted(KEY_ENV))
def test_live_duplicate_request_is_refused_without_a_second_call(provider: str) -> None:
    key = _key(provider)
    model_gateway = _gateway(provider, key)
    budget = model_gateway.new_budget()
    request_id = uuid4()
    connection = ModelConnection(provider, "secret://test", "ready")

    async def run():
        first = await model_gateway.generate(connection, _prompt(provider), budget, request_id)
        second = await model_gateway.generate(connection, _prompt(provider), budget, request_id)
        return first, second

    first, second = asyncio.run(run())
    assert first.status == "completed", first.error
    assert second.error is not None and second.error.code == "duplicate_request"
    assert budget.usage.calls == 1
