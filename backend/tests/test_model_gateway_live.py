"""Optional real-provider tests for the model gateway (D1/D2/D3).

They run only when a provider key is supplied in the local environment, for example

    TRACEX_TEST_OPENAI_API_KEY=... python -m pytest tests/test_model_gateway_live.py

Nothing here is committed with a credential, and the default test run skips every case. These are
the tests that prove the adapters against real provider behaviour; the mocked suites prove the
mapping and the accounting.
"""

from __future__ import annotations

import asyncio
import os
from unittest.mock import Mock
from uuid import uuid4

import pytest

from tracex.core.limits import load_limits
from tracex.intelligence.models.contracts import GenerationRequest
from tracex.intelligence.models.gateway import ModelConnection, ModelUsageRecord, create_gateway
from tracex.intelligence.models.selector import ModelSelector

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


def _gateway(provider: str, key: str, records: list[ModelUsageRecord] | None = None):
    secrets = Mock()
    secrets.get.return_value = key
    return create_gateway(ModelSelector.load(), secrets, load_limits(), development=False,
                          usage_sink=records.append if records is not None else None)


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
