"""D4: outage behaviour at the model layer.

The plan's line is "bounded retry, static fallback, a safe error, and no background retry after a
cancel". These tests pin all four: at most three attempts inside the deadline, a marked static
answer with its reason instead of an empty result or a bare exception, fixed safe messages, and a
cancel that stops the request without leaving a retry behind.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from tests.test_model_gateway import CANARY, CONNECTION, gateway, request, response_error

from tracex.intelligence.models.budget import ReviewBudget
from tracex.intelligence.models.contracts import GenerationResponse, Usage
from tracex.intelligence.models.outage import OUTAGE_CODES, fallback_for, is_outage
from tracex.intelligence.models.providers import ProviderOutput, error_for

ANSWER = ProviderOutput("answer", Usage(input_tokens=10, output_tokens=5, total_tokens=15))


def _outage(status: int) -> Exception:
    return response_error(status)


# --- bounded retry -------------------------------------------------------------------------------

def test_a_persistent_outage_stops_after_three_attempts():
    """503 every time: three attempts, no more, then the marked answer."""
    model_gateway, adapter = gateway(generate=AsyncMock(side_effect=[_outage(503)] * 5))
    budget = ReviewBudget(12, 24_000)
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert adapter.generate.await_count == 3
    assert (result.status, result.error.code) == ("error", "unavailable")
    assert result.model_calls == 3
    assert budget.usage.calls == 3


def test_a_timeout_then_a_success_keeps_the_retry_and_answers_normally():
    model_gateway, adapter = gateway(generate=AsyncMock(side_effect=[TimeoutError, ANSWER]))
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), model_gateway.new_budget(), uuid4()))
    assert result.status == "completed" and result.fallback is None
    assert adapter.generate.await_count == 2


def test_a_rate_limit_past_the_deadline_is_not_retried():
    failure = response_error(429)
    failure.response.headers["retry-after"] = "120"
    model_gateway, adapter = gateway(generate=AsyncMock(side_effect=failure))
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), model_gateway.new_budget(), uuid4()))
    assert (result.error.code, result.fallback.reason) == ("rate_limited", "rate_limited")
    adapter.generate.assert_awaited_once()


def test_verification_outages_stay_bounded_and_never_raise():
    model_gateway, adapter = gateway(verify=AsyncMock(side_effect=_outage(503)))
    result = asyncio.run(model_gateway.verify(CONNECTION))
    assert (result.status, result.error_code) == ("unavailable", "provider_unavailable")
    assert adapter.verify.await_count == 3
    assert CANARY not in result.model_dump_json()


# --- the static fallback -------------------------------------------------------------------------

def test_an_outage_is_answered_with_a_marked_fallback_not_an_empty_result():
    model_gateway, _ = gateway(generate=AsyncMock(side_effect=[_outage(503)] * 3))
    budget = ReviewBudget(12, 24_000)
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert result.content is None
    assert result.fallback is not None
    assert result.fallback.reason == "unavailable"
    assert result.fallback.degraded is True
    assert result.fallback.message == error_for("unavailable").message
    # The two facts the layer knows for certain travel with the answer.
    assert result.fallback.model_calls == result.model_calls == 3
    assert result.fallback.charged_tokens == result.charged_tokens == budget.usage.charged_tokens == 0


def test_the_fallback_reports_the_charge_an_unknown_outcome_kept():
    model_gateway, _ = gateway(generate=AsyncMock(side_effect=[TimeoutError] * 3))
    budget = ReviewBudget(12, 24_000)
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    # 26 tokens reserved per attempt, kept because a timeout may still be billed.
    assert result.fallback.reason == "timeout"
    assert result.fallback.charged_tokens == result.charged_tokens == budget.usage.charged_tokens == 78


def test_the_fallback_is_deterministic_for_the_same_outage():
    def run_once():
        model_gateway, _ = gateway(generate=AsyncMock(side_effect=[_outage(503)] * 3))
        return asyncio.run(model_gateway.generate(CONNECTION, request(), ReviewBudget(12, 24_000), uuid4())).fallback

    assert run_once() == run_once()


def test_a_definitive_failure_is_not_treated_as_an_outage():
    """A bad key, a bad request or an unsupported model is a real fault, not a provider outage."""
    cases = [(401, "invalid"), (400, "provider_error")]
    for status, code in cases:
        model_gateway, _ = gateway(generate=AsyncMock(side_effect=_outage(status)))
        result = asyncio.run(model_gateway.generate(CONNECTION, request(), model_gateway.new_budget(), uuid4()))
        assert result.error.code == code
        assert result.fallback is None
        assert is_outage(code) is False


def test_a_budget_stop_a_duplicate_and_a_bad_request_are_not_outages():
    model_gateway, _ = gateway(generate=AsyncMock(return_value=ANSWER))
    budget = ReviewBudget(1, 24_000)
    request_id = uuid4()
    first = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, request_id))
    duplicate = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, request_id))
    over = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    bad = asyncio.run(model_gateway.generate(CONNECTION, request(model="not-in-the-catalogue"), budget, uuid4()))
    assert first.fallback is None
    assert duplicate.error.code == "duplicate_request" and duplicate.fallback is None
    assert over.error.code == "budget_exceeded" and over.fallback is None
    assert bad.error.code == "invalid_request" and bad.fallback is None


def test_a_completed_answer_carries_no_fallback():
    model_gateway, _ = gateway(generate=AsyncMock(return_value=ANSWER))
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), model_gateway.new_budget(), uuid4()))
    assert result.status == "completed"
    assert result.fallback is None
    assert fallback_for(result) is None


# --- a safe error --------------------------------------------------------------------------------

@pytest.mark.parametrize("code", sorted(OUTAGE_CODES))
def test_every_outage_message_is_safe(code):
    """The answer a report prints carries the fixed message, never provider internals."""
    response = GenerationResponse(
        provider="openai", model="gpt-5.4-mini", status="error", duration_seconds=0.2,
        error=error_for(code), charged_tokens=7, model_calls=2,
    )
    fallback = fallback_for(response)
    assert fallback is not None and fallback.reason == code
    assert fallback.message == error_for(code).message
    for forbidden in ("http", "api.openai.com", "sk-", "Bearer", CANARY, "503", "429", "Retry-After"):
        assert forbidden not in fallback.message


def test_the_typed_error_never_carries_the_provider_body():
    model_gateway, _ = gateway(generate=AsyncMock(side_effect=[_outage(503)] * 3))
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), model_gateway.new_budget(), uuid4()))
    assert CANARY not in result.model_dump_json()
    assert CANARY not in repr(result.fallback)


# --- no background retry after a cancel ----------------------------------------------------------

def test_a_cancel_during_the_backoff_ends_the_request_without_waiting_or_retrying():
    """The provider asked for a 1 s pause before the retry; a cancel must not sit it out."""
    limited = response_error(429)
    limited.response.headers["retry-after"] = "1"
    model_gateway, adapter = gateway(generate=AsyncMock(side_effect=[limited, ANSWER]))
    cancelled = asyncio.Event()

    async def run():
        async def cancel_soon():
            await asyncio.sleep(0.05)
            cancelled.set()

        canceller = asyncio.create_task(cancel_soon())
        baseline = asyncio.all_tasks() - {asyncio.current_task(), canceller}
        started = asyncio.get_running_loop().time()
        result = await model_gateway.generate(CONNECTION, request(), model_gateway.new_budget(), uuid4(), cancelled)
        elapsed = asyncio.get_running_loop().time() - started
        await asyncio.sleep(1.2)  # longer than the pause the provider asked for
        left = asyncio.all_tasks() - {asyncio.current_task(), canceller}
        await canceller
        return result, elapsed, left - baseline

    result, elapsed, left = asyncio.run(run())
    assert result.status == "cancelled"
    assert result.fallback is None  # a cancel is not an outage, so there is nothing to fall back from
    assert elapsed < 0.5  # it returned during the pause, not after it
    assert adapter.generate.await_count == 1  # the retry never happened, then or later
    assert left == set()


def test_a_cancel_during_a_call_abandons_it_without_retrying():
    cancelled = asyncio.Event()

    async def interrupted(*_args):
        cancelled.set()
        await asyncio.sleep(30)

    model_gateway, adapter = gateway(generate=AsyncMock(side_effect=interrupted))
    budget = ReviewBudget(12, 24_000)

    async def run():
        baseline = asyncio.all_tasks() - {asyncio.current_task()}
        result = await model_gateway.generate(CONNECTION, request(), budget, uuid4(), cancelled)
        await asyncio.sleep(0.05)
        return result, asyncio.all_tasks() - {asyncio.current_task()} - baseline

    result, left = asyncio.run(run())
    assert result.status == "cancelled" and result.fallback is None
    adapter.generate.assert_awaited_once()
    assert left == set()
    # The dispatched call was abandoned, so its reservation stays charged, once.
    assert budget.usage.calls == 1 and budget.usage.charged_tokens == 26
