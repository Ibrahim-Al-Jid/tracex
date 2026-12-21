"""D4: outage behaviour at the model layer.

The plan's line is "bounded retry, static fallback, a safe error, and no background retry after a
cancel". These tests pin all four: at most three attempts inside the deadline, a marked static
answer with its reason instead of an empty result or a bare exception, fixed safe messages, and a
cancel that stops the request without leaving a retry behind.
"""

from __future__ import annotations

import asyncio
import logging
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from pydantic import ValidationError
from tests.test_model_gateway import CANARY, CONNECTION, gateway, request, response_error

from tracex.agents.models.budget import ReviewBudget
from tracex.agents.models.outage import fallback as build_fallback
from tracex.agents.models.outage import fallback_for, is_outage
from tracex.agents.models.providers import ProviderOutput, error_for
from tracex.core.model_contracts import GATEWAY_ERROR_MESSAGES, GatewayError, GenerationResponse, StaticFallback, Usage
from tracex.infrastructure.secrets.store import SecretStoreMissing, SecretStoreUnavailable, UnclassifiedStoreFault

ANSWER = ProviderOutput("answer", Usage(input_tokens=10, output_tokens=5, total_tokens=15))


def _outage(status: int) -> Exception:
    return response_error(status)


def _outage_exception(code: str) -> Exception | type[Exception]:
    """The failure that ends a request with each outage code."""
    if code == "unavailable":
        return response_error(503)
    if code == "timeout":
        return TimeoutError
    limited = response_error(429)
    limited.response.headers["retry-after"] = "120"
    return limited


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
    """Regression pin for the verification path D4 relies on: this branch does not change verify()."""
    model_gateway, adapter = gateway(verify=AsyncMock(side_effect=_outage(503)))
    result = asyncio.run(model_gateway.verify(CONNECTION))
    assert (result.status, result.error_code) == ("unavailable", "provider_unavailable")
    assert adapter.verify.await_count == 3
    assert CANARY not in result.model_dump_json()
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
    # A 503 may come from a proxy after the model ran, so its reservation stays charged (26 tokens x 3).
    assert result.fallback.charged_tokens == result.charged_tokens == budget.usage.charged_tokens == 78


def test_the_fallback_reports_the_charge_an_unknown_outcome_kept():
    model_gateway, _ = gateway(generate=AsyncMock(side_effect=[TimeoutError] * 3))
    budget = ReviewBudget(12, 24_000)
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    # 26 tokens reserved per attempt, kept because a timeout may still be billed.
    assert result.fallback is not None and result.fallback.reason == "timeout"
    assert budget.usage.charged_tokens == 78
    assert result.charged_tokens == 78
    assert result.fallback.charged_tokens == 78
def test_the_fallback_is_deterministic_for_the_same_outage():
    def run_once():
        model_gateway, _ = gateway(generate=AsyncMock(side_effect=[_outage(503)] * 3))
        return asyncio.run(model_gateway.generate(CONNECTION, request(), ReviewBudget(12, 24_000), uuid4())).fallback

    first, second = run_once(), run_once()
    assert first is not None and second is not None
    assert first == second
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
    assert result.status == "completed" and result.content == "answer"
    assert result.fallback is None
    assert fallback_for(result) is None


@pytest.mark.parametrize("code", ["rate_limited", "timeout", "unavailable"])
def test_every_outage_message_is_safe(code):
    """Each outage the gateway answers carries the fixed message, never provider internals."""
    model_gateway, _ = gateway(generate=AsyncMock(side_effect=_outage_exception(code)))
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), ReviewBudget(12, 24_000), uuid4()))
    assert result.fallback is not None
    assert result.fallback.reason == code
    assert result.fallback.message == error_for(code).message
    for forbidden in ("http", "api.openai.com", "sk-", "Bearer", CANARY, "503", "429", "Retry-After"):
        assert forbidden not in result.fallback.message
def test_the_answer_and_its_fallback_never_carry_the_provider_body():
    model_gateway, _ = gateway(generate=AsyncMock(side_effect=[_outage(503)] * 3))
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), model_gateway.new_budget(), uuid4()))
    assert result.fallback is not None
    assert CANARY not in result.model_dump_json()
    assert CANARY not in repr(result.fallback)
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
        # Read the leftovers before any sleep: a leaked task must be visible here, not tidied away by time.
        left = asyncio.all_tasks() - {asyncio.current_task()} - baseline
        await asyncio.sleep(0.05)
        return result, left

    result, left = asyncio.run(run())
    assert result.status == "cancelled" and result.fallback is None
    adapter.generate.assert_awaited_once()
    assert left == set()
    # The dispatched call was abandoned, so its reservation stays charged, once, and the answer says so.
    assert budget.usage.calls == 1 and budget.usage.charged_tokens == 26
    assert result.charged_tokens == 26


# --- local faults are not outages ----------------------------------------------------------------

def test_a_missing_secret_is_definitive_and_never_falls_back():
    """A deleted or undecryptable secret is permanent: replace the key, and no provider call was made."""
    model_gateway, adapter = gateway()
    model_gateway.secrets.get.side_effect = SecretStoreMissing("secret not available")
    budget = ReviewBudget(12, 24_000)
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert (result.status, result.error.code) == ("error", "credential_unavailable")
    assert result.error.retryable is False
    assert result.fallback is None
    assert result.model_calls == 0 and budget.usage.calls == 0
    adapter.generate.assert_not_awaited()


def test_a_store_outage_is_retryable_and_never_falls_back():
    """The store is ours, not the provider's: the request can be retried, and it never gets the fallback."""
    for failure in (SecretStoreUnavailable("store down"), SecretStoreUnavailable("connection reset")):
        model_gateway, adapter = gateway()
        model_gateway.secrets.get.side_effect = failure
        budget = ReviewBudget(12, 24_000)
        request_id = uuid4()
        for _ in range(3):
            result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, request_id))
            assert (result.status, result.error.code) == ("error", "secret_store_unavailable")
            assert result.error.retryable is True
            assert result.fallback is None
            assert result.model_calls == 0
        # Three failed attempts charged nothing and left the request retryable rather than in flight.
        assert budget.usage.calls == 0 and budget.usage.charged_tokens == 0
        model_gateway.secrets.get.side_effect = None
        recovered = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, request_id))
        assert recovered.status == "completed"
        adapter.generate.assert_awaited_once()


def test_a_raw_store_error_nothing_classified_escapes_as_our_own_fault():
    """A store failure outside the port's answers is ours, so it is raised rather than answered as a retryable outage.

    The gateway converts each answer the port declares, and the connection errors it treats as transient. What is left is
    a failure from neither, and it is raised as UnclassifiedStoreFault for the task-level branch to answer: not a
    retryable store outage a caller would try again, and not a static fallback.
    """
    model_gateway, adapter = gateway()
    model_gateway.secrets.get.side_effect = RuntimeError("the store failed in a way nothing classified")
    with pytest.raises(UnclassifiedStoreFault):
        asyncio.run(model_gateway.generate(CONNECTION, request(), ReviewBudget(12, 24_000), uuid4()))
    adapter.generate.assert_not_awaited()


def test_a_failing_readiness_policy_is_definitive_and_never_falls_back():
    """The policy is our own code: a failure in it is a local fault, not a provider outage."""
    model_gateway, adapter = gateway()
    model_gateway.is_current_ready = Mock(side_effect=RuntimeError("policy bug"))
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), model_gateway.new_budget(), uuid4()))
    assert result.error.code == "connection_not_ready"
    assert result.fallback is None
    adapter.generate.assert_not_awaited()


# --- the boundaries ------------------------------------------------------------------------------

def test_a_retry_delay_equal_to_the_remaining_time_ends_the_request(monkeypatch):
    """The pause is compared with `>=`: a pause that would fill the remaining time is not slept."""
    limited = response_error(429)
    limited.response.headers["retry-after"] = "1"
    model_gateway, adapter = gateway(generate=AsyncMock(side_effect=limited))
    # A frozen clock makes the remaining time exactly the request timeout, so delay == remaining.
    monkeypatch.setattr("tracex.agents.models.gateway.monotonic", lambda: 1000.0)
    result = asyncio.run(model_gateway.generate(
        CONNECTION, request(timeout_seconds=1), model_gateway.new_budget(), uuid4()))
    assert result.error.code == "rate_limited"
    assert result.fallback.reason == "rate_limited"
    adapter.generate.assert_awaited_once()


def test_a_cancel_that_lands_between_attempts_ends_the_request_as_cancelled(monkeypatch):
    """The loop-top guard: a cancel arriving after the retry pause ends the request as cancelled.

    The interleaving is a race in real time, so the pause is made to complete and land the cancel as it
    returns. The clock is moved past the deadline at the same moment, which is what makes the guard
    observable: without it the next iteration would answer `timeout`, and a cancel is not a timeout.
    """
    from tracex.agents.models import gateway as gateway_module

    class Clock:
        now = 1000.0

        def __call__(self) -> float:
            return self.now

    clock = Clock()
    monkeypatch.setattr(gateway_module, "monotonic", clock)
    cancelled = asyncio.Event()
    real_run = gateway_module._run

    async def run(operation, deadline, flag):
        if getattr(operation, "func", None) is asyncio.sleep:
            cancelled.set()
            clock.now = deadline + 1
            return None
        return await real_run(operation, deadline, flag)

    monkeypatch.setattr(gateway_module, "_run", run)
    model_gateway, adapter = gateway(generate=AsyncMock(side_effect=response_error(503)))
    result = asyncio.run(model_gateway.generate(
        CONNECTION, request(), model_gateway.new_budget(), uuid4(), cancelled))
    assert (result.status, result.error.code) == ("cancelled", "cancelled")
    assert result.fallback is None
    adapter.generate.assert_awaited_once()

def test_a_readiness_failure_at_the_count_call_is_the_same_answer_as_in_the_loop():
    """One answer for one fault: the count-call check and the per-attempt check agree."""
    count_case, count_adapter = gateway()
    count_case.is_current_ready = Mock(side_effect=[True, RuntimeError("policy bug")])
    at_count = asyncio.run(count_case.generate(CONNECTION, request(), count_case.new_budget(), uuid4()))

    loop_case, loop_adapter = gateway()
    loop_case.is_current_ready = Mock(side_effect=[True, True, RuntimeError("policy bug")])
    in_loop = asyncio.run(loop_case.generate(CONNECTION, request(), loop_case.new_budget(), uuid4()))

    assert at_count.error.code == in_loop.error.code == "connection_not_ready"
    assert at_count.fallback is None and in_loop.fallback is None
    count_adapter.count_tokens.assert_not_awaited()
    count_adapter.generate.assert_not_awaited()
    loop_adapter.generate.assert_not_awaited()
def test_a_cancel_in_the_same_tick_as_a_completed_call_settles_the_answer():
    """The provider did the work and billed for it: the answer is settled, not discarded as cancelled."""
    cancelled = asyncio.Event()

    async def answer_and_cancel(*_args):
        cancelled.set()
        return ANSWER

    model_gateway, adapter = gateway(generate=AsyncMock(side_effect=answer_and_cancel))
    budget = ReviewBudget(12, 24_000)
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4(), cancelled))
    assert result.status == "completed"
    assert result.content == "answer"
    assert result.fallback is None
    # The review pays the reported usage, not the whole reservation, and the request is not cancelled.
    assert result.charged_tokens == budget.usage.charged_tokens == 15
    adapter.generate.assert_awaited_once()


def test_a_deadline_that_passes_during_the_readiness_check_dispatches_nothing(monkeypatch):
    """The readiness check is a round trip, and the deadline can land during it: the reservation comes back.

    There is one guard, not two: the dispatched flag sees that the call never went out and returns the
    reservation, so a deadline that passes here costs no call slot and no tokens.
    """
    from tracex.agents.models import gateway as gateway_module

    class Clock:
        now = 1000.0

        def __call__(self) -> float:
            return self.now

    clock = Clock()
    monkeypatch.setattr(gateway_module, "monotonic", clock)
    calls = {"readiness": 0}

    def policy(_connection):
        calls["readiness"] += 1
        if calls["readiness"] == 3:  # the per-attempt check eats the whole deadline
            clock.now = 10_000.0
        return True

    model_gateway, adapter = gateway()
    model_gateway.is_current_ready = policy
    budget = ReviewBudget(12, 24_000)
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert result.error.code == "deadline_exceeded"
    assert result.model_calls == 0 and result.fallback.reason == "deadline_exceeded"
    # The safe message for our own clock is its own, so a report cannot call it a provider timeout.
    assert result.fallback.message == error_for("deadline_exceeded").message
    assert "provider" not in result.fallback.message
    # Nothing was reserved, so no call slot was spent and nothing was charged.
    assert budget.usage.calls == 0 and budget.usage.charged_tokens == 0
    adapter.generate.assert_not_awaited()


def test_a_call_that_never_went_out_is_not_charged(monkeypatch):
    """The window between the re-check and the dispatch: a call the provider never saw costs nothing."""
    from tracex.agents.models import gateway as gateway_module

    real_run = gateway_module._run

    async def run(operation, deadline, flag):
        if getattr(operation, "__name__", "") == "call":
            raise TimeoutError  # the deadline closed before the call could be made
        return await real_run(operation, deadline, flag)

    monkeypatch.setattr(gateway_module, "_run", run)
    model_gateway, adapter = gateway(generate=AsyncMock(return_value=ANSWER))
    budget = ReviewBudget(12, 24_000)
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert result.error.code == "deadline_exceeded"
    assert result.model_calls == 0
    assert result.charged_tokens == budget.usage.charged_tokens == 0
    # The call never went out, so it does not count against the review's call limit either.
    assert budget.usage.calls == 0
    adapter.generate.assert_not_awaited()


def test_the_deadline_starts_when_the_request_starts_not_after_the_count(monkeypatch):
    """A slow secret read or count must eat the request's own time, not extend it."""
    from tracex.agents.models import gateway as gateway_module

    class Clock:
        now = 1000.0

        def __call__(self) -> float:
            return self.now

    clock = Clock()
    monkeypatch.setattr(gateway_module, "monotonic", clock)

    async def slow_count(*_args):
        clock.now = 10_000.0  # the metadata request outlived the deadline
        return 10

    model_gateway, adapter = gateway(count_tokens=AsyncMock(side_effect=slow_count))
    budget = ReviewBudget(12, 24_000)
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert result.error.code == "deadline_exceeded"
    assert result.model_calls == 0
    assert budget.usage.calls == 0 and budget.usage.charged_tokens == 0
    adapter.generate.assert_not_awaited()


# --- the fallback is a contract, not prose --------------------------------------------------------

def test_the_fallback_can_only_carry_an_outage_code_and_a_true_degraded_flag():
    # Each case carries the right fixed message, so only the code and the flag can be what fails.
    with pytest.raises(ValidationError):
        StaticFallback(reason="invalid", message=error_for("invalid").message, model_calls=0, charged_tokens=0)
    with pytest.raises(ValidationError):
        StaticFallback(reason="timeout", message=error_for("timeout").message, degraded=False,
                       model_calls=0, charged_tokens=0)


def test_a_fallback_must_answer_the_outage_error_it_carries():
    answer = build_fallback("unavailable", model_calls=1, charged_tokens=0)
    with pytest.raises(ValidationError):
        GenerationResponse(provider="openai", model="m", status="error", duration_seconds=0.1,
                           error=error_for("invalid"), fallback=answer)
    with pytest.raises(ValidationError):
        GenerationResponse(provider="openai", model="m", status="completed", duration_seconds=0.1, fallback=answer)


def test_the_fallback_message_is_the_fixed_one_and_not_whatever_the_error_carried():
    """The safe text is the fixed message for the code: a provider's own words cannot be carried at all."""
    with pytest.raises(ValidationError):
        GatewayError(code="unavailable", message="upstream said: boom", retryable=True)
    response = GenerationResponse(
        provider="openai", model="m", status="error", duration_seconds=0.1,
        error=error_for("unavailable"), charged_tokens=0, model_calls=1,
        fallback=build_fallback("unavailable", model_calls=1, charged_tokens=0),
    )
    rebuilt = fallback_for(response)
    assert rebuilt is not None
    assert rebuilt.message == error_for("unavailable").message


def test_an_error_carries_the_fixed_message_and_its_own_retry_flag():
    """Both halves of an error are facts about its code, not text or flags a provider or caller supplies."""
    with pytest.raises(ValidationError):
        GatewayError(code="unavailable", message="upstream said: sk-LEAK http://x 503", retryable=True)
    with pytest.raises(ValidationError):
        GatewayError(code="unavailable", message=error_for("unavailable").message, retryable=False)
    with pytest.raises(ValidationError):
        GatewayError(code="invalid", message=error_for("invalid").message, retryable=True)
    fixed = error_for("unavailable")
    assert fixed.message == GATEWAY_ERROR_MESSAGES["unavailable"][0]
    assert fixed.retryable is True


def test_the_fixed_message_table_cannot_be_rewritten():
    """A mutable table would let code rewrite a message and the check that guards it in one step."""
    with pytest.raises(TypeError):
        GATEWAY_ERROR_MESSAGES["unavailable"] = ("anything", True)  # type: ignore[index]
    assert GATEWAY_ERROR_MESSAGES["unavailable"][0] == error_for("unavailable").message


# --- a programming error is logged by type, never by content --------------------------------------

def test_a_readiness_bug_is_logged_by_type_and_never_with_the_record(caplog):
    model_gateway, _ = gateway()
    model_gateway.is_current_ready = Mock(side_effect=RuntimeError(f"policy bug {CANARY}"))
    with caplog.at_level(logging.DEBUG):
        asyncio.run(model_gateway.generate(CONNECTION, request(), model_gateway.new_budget(), uuid4()))
    assert "RuntimeError" in caplog.text
    assert CANARY not in caplog.text


def test_an_unreadable_secret_is_logged_by_type_and_never_with_the_secret(caplog):
    model_gateway, _ = gateway()
    model_gateway.secrets.get.side_effect = RuntimeError(f"store exploded {CANARY}")
    with caplog.at_level(logging.DEBUG), pytest.raises(UnclassifiedStoreFault):
        asyncio.run(model_gateway.generate(CONNECTION, request(), model_gateway.new_budget(), uuid4()))
    assert "RuntimeError" in caplog.text
    assert CANARY not in caplog.text


# --- the SDK loggers stay silent ------------------------------------------------------------------

def test_the_sdk_loggers_are_pinned_above_critical(caplog):
    """SDK debug traces can carry request bodies and authorization headers, so they are muted."""
    for name in ("openai", "anthropic", "google_genai", "google.genai", "httpx", "httpcore", "httpx2", "httpcore2"):
        assert logging.getLogger(name).level == logging.CRITICAL + 1
    with caplog.at_level(logging.DEBUG):
        logging.getLogger("httpx").debug("request body %s", CANARY)
    assert CANARY not in caplog.text

def test_a_cancel_before_the_dispatch_spends_no_call_slot(monkeypatch):
    from tracex.agents.models import gateway as gateway_module

    real_run = gateway_module._run

    async def run(operation, deadline, flag):
        if getattr(operation, "__name__", "") == "call":
            raise gateway_module.ReviewCancelled
        return await real_run(operation, deadline, flag)

    monkeypatch.setattr(gateway_module, "_run", run)
    model_gateway, adapter = gateway(generate=AsyncMock(return_value=ANSWER))
    budget = ReviewBudget(12, 24_000)
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4(), asyncio.Event()))
    assert (result.status, result.error.code) == ("cancelled", "cancelled")
    assert result.model_calls == 0
    assert budget.usage.calls == 0 and budget.usage.charged_tokens == 0
    adapter.generate.assert_not_awaited()

def test_the_gateway_validates_the_fallback_it_attaches(monkeypatch):
    """answer() rebuilds the response through validation, so a bad fallback cannot slip in via model_copy."""
    from tracex.agents.models import gateway as gateway_module

    wrong = build_fallback("timeout", model_calls=1, charged_tokens=0).model_copy(update={"message": "x"})
    monkeypatch.setattr(gateway_module, "fallback", lambda *_args, **_kwargs: wrong)
    model_gateway, _ = gateway(generate=AsyncMock(side_effect=[_outage(503)] * 3))
    with pytest.raises(ValidationError):
        asyncio.run(model_gateway.generate(CONNECTION, request(), model_gateway.new_budget(), uuid4()))

def test_the_response_contract_is_total():
    """An outage always carries its fallback, and a fallback never contradicts its response."""
    outage = error_for("unavailable")
    good = build_fallback("unavailable", model_calls=1, charged_tokens=0)
    with pytest.raises(ValidationError):
        GenerationResponse(provider="openai", model="m", status="error", duration_seconds=0.1,
                           error=outage, charged_tokens=0, model_calls=1)
    with pytest.raises(ValidationError):
        GenerationResponse(provider="openai", model="m", status="error", duration_seconds=0.1,
                           error=outage, charged_tokens=3, model_calls=1, fallback=good)
    with pytest.raises(ValidationError):
        GenerationResponse(provider="openai", model="m", status="completed", duration_seconds=0.1,
                           error=outage, charged_tokens=0, model_calls=1, fallback=good)
    with pytest.raises(ValidationError):
        GenerationResponse(provider="openai", model="m", status="error", duration_seconds=0.1,
                           charged_tokens=0, model_calls=1)
    # And the valid shape round-trips.
    valid = GenerationResponse(provider="openai", model="m", status="error", duration_seconds=0.1,
                               error=outage, charged_tokens=0, model_calls=1, fallback=good)
    assert valid.fallback is not None and valid.fallback.message == error_for("unavailable").message


def test_a_call_that_fails_in_the_same_tick_as_the_cancel_settles_its_outcome():
    """The rule is settle what finished, then apply the cancel: a definitive answer stands."""
    cancelled = asyncio.Event()

    async def reject_and_cancel(*_args):
        cancelled.set()
        raise response_error(401)

    model_gateway, _ = gateway(generate=AsyncMock(side_effect=reject_and_cancel))
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), model_gateway.new_budget(), uuid4(), cancelled))
    assert (result.status, result.error.code) == ("error", "invalid")
    assert result.fallback is None


def test_a_retryable_failure_in_the_same_tick_as_the_cancel_ends_as_cancelled():
    """The same rule the other way: what is left is a retry, and a cancel is never retried."""
    cancelled = asyncio.Event()

    async def fail_and_cancel(*_args):
        cancelled.set()
        raise response_error(503)

    model_gateway, _ = gateway(generate=AsyncMock(side_effect=fail_and_cancel))
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), model_gateway.new_budget(), uuid4(), cancelled))
    assert (result.status, result.error.code) == ("cancelled", "cancelled")
    assert result.fallback is None


def test_a_cancel_that_lands_with_the_last_retryable_failure_ends_as_cancelled():
    """The third failure has no retry left to stop, so the guard has to be at the return, not the loop top."""
    cancelled = asyncio.Event()
    calls = {"n": 0}

    async def fail_three_times(*_args):
        calls["n"] += 1
        if calls["n"] == 3:
            cancelled.set()
        raise response_error(503)

    model_gateway, adapter = gateway(generate=AsyncMock(side_effect=fail_three_times))
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), model_gateway.new_budget(), uuid4(), cancelled))
    assert (result.status, result.error.code) == ("cancelled", "cancelled")
    assert result.fallback is None
    assert adapter.generate.await_count == 3


def test_a_count_that_outlives_the_deadline_is_the_deadline_not_a_provider_timeout(monkeypatch):
    """The count request follows the secret read's rule: past the deadline is our clock, earlier is a timeout."""
    from tracex.agents.models import gateway as gateway_module

    class Clock:
        now = 1000.0

        def __call__(self) -> float:
            return self.now

    clock = Clock()
    monkeypatch.setattr(gateway_module, "monotonic", clock)

    async def count_past_the_deadline(*_args):
        clock.now = 10_000.0  # the count burns the whole request timeout
        raise TimeoutError

    late, late_adapter = gateway()
    late_adapter.count_tokens = AsyncMock(side_effect=count_past_the_deadline)
    past = asyncio.run(late.generate(CONNECTION, request(timeout_seconds=1), late.new_budget(), uuid4()))
    assert (past.status, past.error.code) == ("error", "deadline_exceeded")
    assert past.fallback is not None and past.fallback.reason == "deadline_exceeded"
    assert past.model_calls == 0
    late_adapter.generate.assert_not_awaited()

    early, early_adapter = gateway()
    early_adapter.count_tokens = AsyncMock(side_effect=TimeoutError)
    before = asyncio.run(early.generate(CONNECTION, request(timeout_seconds=1), early.new_budget(), uuid4()))
    # The deadline is still ahead, so this is the count's own timeout and a provider outage.
    assert (before.error.code, before.fallback.reason) == ("timeout", "timeout")
    early_adapter.generate.assert_not_awaited()


def test_a_fallback_can_only_carry_the_fixed_message_for_its_reason():
    """The message is not free text: a caller cannot attach its own wording, and the built one passes."""
    with pytest.raises(ValidationError):
        StaticFallback(reason="unavailable", message="upstream said: boom", model_calls=0, charged_tokens=0)
    with pytest.raises(ValidationError):
        StaticFallback(reason="unavailable", message=error_for("timeout").message, model_calls=0, charged_tokens=0)
    fixed = build_fallback("unavailable", model_calls=1, charged_tokens=0)
    assert fixed.message == error_for("unavailable").message


def test_the_status_and_the_error_code_are_tied_together():
    """A cancelled answer carries the cancelled code, an error answer carries another one, and both are total."""
    with pytest.raises(ValidationError):
        GenerationResponse(provider="openai", model="m", status="cancelled", duration_seconds=0.1,
                           error=error_for("unavailable"), charged_tokens=0, model_calls=1,
                           fallback=build_fallback("unavailable", model_calls=1, charged_tokens=0))
    with pytest.raises(ValidationError):
        GenerationResponse(provider="openai", model="m", status="error", duration_seconds=0.1,
                           error=error_for("cancelled"), charged_tokens=0, model_calls=0)
    with pytest.raises(ValidationError):
        GenerationResponse(provider="openai", model="m", status="cancelled", duration_seconds=0.1,
                           charged_tokens=0, model_calls=0)
    # Provider text rides out only on a completed answer, never on an error or a cancel a caller may print.
    with pytest.raises(ValidationError):
        GenerationResponse(provider="openai", model="m", status="error", duration_seconds=0.1,
                           content="model text the provider produced", error=error_for("unavailable"),
                           charged_tokens=0, model_calls=1,
                           fallback=build_fallback("unavailable", model_calls=1, charged_tokens=0))
    with pytest.raises(ValidationError):
        GenerationResponse(provider="openai", model="m", status="cancelled", duration_seconds=0.1,
                           content="model text the provider produced", error=error_for("cancelled"),
                           charged_tokens=0, model_calls=0)
    with pytest.raises(ValidationError):
        GenerationResponse(provider="openai", model="m", status="completed", content="  ", duration_seconds=0.1,
                           charged_tokens=0, model_calls=1)
    cancelled = GenerationResponse(provider="openai", model="m", status="cancelled", duration_seconds=0.1,
                                   error=error_for("cancelled"), charged_tokens=0, model_calls=0)
    assert cancelled.error is not None and cancelled.error.code == "cancelled"


def test_a_reservation_can_only_be_given_back_once():
    """A second release or abandon cannot return a slot or tokens another in-flight call holds."""
    budget = ReviewBudget(12, 24_000)
    reservation = budget.reserve(26)
    assert reservation is not None
    budget.abandon(reservation)
    budget.abandon(reservation)
    budget.release(reservation)
    assert budget.usage.calls == 0 and budget.usage.charged_tokens == 0

    held = budget.reserve(26)
    assert held is not None
    first = budget.reserve(26)
    assert first is not None
    budget.abandon(held)
    # The other call is still in flight, so its slot and its charge are untouched.
    assert budget.usage.calls == 1 and budget.usage.charged_tokens == 26


def test_settling_a_reservation_that_was_given_back_changes_nothing():
    """A reservation settles once: a settle after an abandon or a second settle cannot move the charge."""
    budget = ReviewBudget(12, 100)
    given_back = budget.reserve(60)
    assert given_back is not None
    budget.abandon(given_back)
    budget.settle(given_back, 10)
    # Without the guard this leaves charged_tokens at -50 and frees budget another call should not have.
    assert (budget.usage.calls, budget.usage.charged_tokens) == (0, 0)

    settled = budget.reserve(100)
    assert settled is not None
    budget.settle(settled, 30)
    budget.settle(settled, 10)
    assert (budget.usage.calls, budget.usage.charged_tokens) == (1, 30)


# --- review fixes: what a rejection releases, zero usage, malformed output, cancelled row writes ---------

@pytest.mark.parametrize("status", [408, 500, 502, 504, 529])
def test_a_timeout_or_server_error_keeps_the_reservation_because_it_may_have_been_billed(status):
    model_gateway, _ = gateway(generate=AsyncMock(side_effect=[_outage(status)] * 3))
    budget = ReviewBudget(12, 24_000)
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert result.charged_tokens == budget.usage.charged_tokens == 78
    assert result.fallback is not None and result.fallback.charged_tokens == 78


@pytest.mark.parametrize("status", [400, 401, 403, 404, 429])
def test_a_refusal_below_500_releases_the_reservation_but_keeps_the_slot(status):
    model_gateway, _ = gateway(generate=AsyncMock(side_effect=[_outage(status)] * 3))
    budget = ReviewBudget(12, 24_000)
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert result.charged_tokens == budget.usage.charged_tokens == 0
    assert budget.usage.calls == result.model_calls


def test_reported_zero_usage_beside_an_answer_is_unknown_and_keeps_the_reservation():
    from tracex.core.model_contracts import Usage

    output = ProviderOutput("an answer", Usage(input_tokens=0, output_tokens=0, total_tokens=0))
    model_gateway, _ = gateway(generate=AsyncMock(return_value=output))
    budget = ReviewBudget(12, 24_000)
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert result.status == "completed"
    assert result.charged_tokens == budget.usage.charged_tokens == 26


@pytest.mark.parametrize("content", ["", "   \n"])
def test_zero_reported_usage_with_an_empty_answer_is_unknown_too(content):
    from tracex.core.model_contracts import Usage

    output = ProviderOutput(content, Usage(input_tokens=0, output_tokens=0, total_tokens=0))
    model_gateway, _ = gateway(generate=AsyncMock(return_value=output))
    budget = ReviewBudget(12, 24_000)
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert (result.status, result.error.code) == ("error", "malformed_response")
    assert result.charged_tokens == budget.usage.charged_tokens == 26


@pytest.mark.parametrize(("count", "status", "calls", "charged"), [(7000, 503, 2, 18_096), (9000, 504, 2, 22_096)])
def test_retries_that_drain_the_cap_with_kept_reservations_end_as_the_outage_with_its_fallback(count, status, calls, charged):
    late = ProviderOutput("late", Usage(input_tokens=1, output_tokens=1, total_tokens=2))
    model_gateway, adapter = gateway(count_tokens=AsyncMock(return_value=count),
                                     generate=AsyncMock(side_effect=[_outage(status)] * 2 + [late]))
    budget = ReviewBudget(12, 24_000)
    result = asyncio.run(model_gateway.generate(CONNECTION, request(max_output_tokens=2048), budget, uuid4()))
    assert adapter.generate.await_count == calls
    assert (result.status, result.error.code) == ("error", "unavailable")
    assert result.fallback is not None and result.fallback.reason == "unavailable"
    assert result.model_calls == result.fallback.model_calls == calls
    assert result.charged_tokens == result.fallback.charged_tokens == budget.usage.charged_tokens == charged


def test_a_budget_refusal_not_caused_by_kept_reservations_is_still_budget_exceeded():
    # A released 429 keeps nothing, so a refusal after it has nothing to do with an outage.
    model_gateway, _ = gateway(count_tokens=AsyncMock(return_value=7000))
    budget = ReviewBudget(12, 12_000)
    assert budget.reserve(9_000) is not None
    result = asyncio.run(model_gateway.generate(CONNECTION, request(max_output_tokens=2048), budget, uuid4()))
    assert result.error.code == "budget_exceeded" and result.fallback is None


def test_a_stopped_review_after_a_kept_outage_is_still_budget_exceeded():
    """Another call's overspend stopped the review: the refusal is not this request's outage."""
    budget = ReviewBudget(12, 24_000)
    other = budget.reserve(100)
    assert other is not None

    async def overspend_then_503(*_args):
        budget.settle(other, 200)  # reports more than it reserved, which stops the review
        raise _outage(503)

    model_gateway, _ = gateway(generate=AsyncMock(side_effect=overspend_then_503))
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert result.error.code == "budget_exceeded" and result.fallback is None
    assert result.model_calls == 1


def test_the_call_limit_reached_with_other_requests_after_a_kept_outage_is_still_budget_exceeded():
    budget = ReviewBudget(2, 24_000)
    assert budget.reserve(10) is not None  # another request holds one of the two call slots
    model_gateway, adapter = gateway(generate=AsyncMock(side_effect=[_outage(503)] * 3))
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert adapter.generate.await_count == 1
    assert result.error.code == "budget_exceeded" and result.fallback is None


def test_tokens_held_by_other_requests_are_still_budget_exceeded_when_nothing_was_kept():
    budget = ReviewBudget(12, 24_000)
    assert budget.reserve(20_000) is not None
    model_gateway, adapter = gateway(count_tokens=AsyncMock(return_value=3000))
    result = asyncio.run(model_gateway.generate(CONNECTION, request(max_output_tokens=2048), budget, uuid4()))
    assert result.error.code == "budget_exceeded" and result.fallback is None
    adapter.generate.assert_not_awaited()


def test_a_released_429_after_a_kept_503_does_not_forget_the_outage_when_the_cap_runs_out():
    class AnotherRequestReservesBeforeTheThirdAttempt(ReviewBudget):
        reservations = 0

        def try_reserve(self, tokens, request_id=None):
            self.reservations += 1
            if self.reservations == 3:
                # another request reserves during the pause before the third attempt
                super().try_reserve(8_000, request_id)
            return super().try_reserve(tokens, request_id)

    budget = AnotherRequestReservesBeforeTheThirdAttempt(12, 24_000)
    # Attempt 1 is a 503 (kept), attempt 2 is a 429 (released), attempt 3 no longer fits.
    model_gateway, adapter = gateway(count_tokens=AsyncMock(return_value=7000),
                                     generate=AsyncMock(side_effect=[_outage(503), _outage(429), _outage(503)]))
    result = asyncio.run(model_gateway.generate(CONNECTION, request(max_output_tokens=2048), budget, uuid4()))
    assert adapter.generate.await_count == 2
    assert (result.status, result.error.code) == ("error", "unavailable")
    assert result.fallback is not None and result.fallback.model_calls == 2
    assert result.charged_tokens == 9048  # the kept 503 only; the 429 was released


def test_a_cancel_during_the_row_writes_of_a_crashed_request_still_writes_every_row():
    import threading
    import time

    records = []
    started = threading.Event()

    def slow_sink(record):
        started.set()
        time.sleep(0.3)
        records.append(record)

    # Attempt 1 is a 503 that keeps its reservation; attempt 2 dies with a BaseException after dispatch.
    model_gateway, _ = gateway(usage_sink=slow_sink, generate=AsyncMock(side_effect=[_outage(503), SystemExit(1)]))
    budget = ReviewBudget(12, 24_000)

    async def scenario():
        task = asyncio.ensure_future(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
        while not started.is_set():
            await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises((asyncio.CancelledError, SystemExit)):
            await task
        deadline = asyncio.get_running_loop().time() + 10
        while len(records) < 2 and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.02)

    asyncio.run(scenario())
    assert [(r.status, r.charged_tokens) for r in records] == [("error", 26), ("error", 26)]
    assert sum(r.charged_tokens for r in records) == budget.usage.charged_tokens == 52


def test_usage_that_only_looks_like_usage_is_a_malformed_response_with_one_row_and_its_charge():
    from types import SimpleNamespace

    records = []
    lookalike = SimpleNamespace(input_tokens=4, output_tokens=4, total_tokens=8)
    model_gateway, _ = gateway(generate=AsyncMock(return_value=ProviderOutput("answer", lookalike)), usage_sink=records.append)
    budget = ReviewBudget(12, 24_000)
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert (result.status, result.error.code) == ("error", "malformed_response")
    assert result.charged_tokens == budget.usage.charged_tokens == 26
    assert [(r.status, r.error_code, r.charged_tokens) for r in records] == [("error", "malformed_response", 26)]


def test_a_same_id_retry_after_a_drained_first_call_is_budget_exceeded_without_the_outage_memory():
    """The outage rule holds within one dispatch: nothing carries across a retry of the same id."""
    model_gateway, _ = gateway(count_tokens=AsyncMock(return_value=7000), generate=AsyncMock(side_effect=[_outage(503)] * 6))
    budget = ReviewBudget(12, 24_000)
    request_id = uuid4()
    first = asyncio.run(model_gateway.generate(CONNECTION, request(max_output_tokens=2048), budget, request_id))
    assert first.error.code == "unavailable" and first.fallback is not None
    second = asyncio.run(model_gateway.generate(CONNECTION, request(max_output_tokens=2048), budget, request_id))
    assert second.error.code == "budget_exceeded" and second.fallback is None


def test_a_cancel_before_the_reservation_does_not_strand_the_request_id():
    """A wait_for timeout during a slow token count must leave the id retryable, not in flight forever."""
    calls = 0

    async def slow_then_fast(*_args):
        nonlocal calls
        calls += 1
        if calls == 1:
            await asyncio.sleep(30)
        return 10

    model_gateway, _ = gateway(count_tokens=AsyncMock(side_effect=slow_then_fast))
    budget = ReviewBudget(12, 24_000)
    request_id = uuid4()

    async def scenario():
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(model_gateway.generate(CONNECTION, request(), budget, request_id), 0.3)
        return await model_gateway.generate(CONNECTION, request(), budget, request_id)

    retry = asyncio.run(scenario())
    assert retry.status == "completed"
    assert budget.usage.calls == 1


@pytest.mark.parametrize("bad", [None, object(), "text"])
def test_malformed_adapter_output_is_an_answer_that_keeps_its_row_and_charge(bad):
    records = []
    model_gateway, _ = gateway(generate=AsyncMock(return_value=bad), usage_sink=records.append)
    budget = ReviewBudget(12, 24_000)
    result = asyncio.run(model_gateway.generate(CONNECTION, request(), budget, uuid4()))
    assert (result.status, result.error.code) == ("error", "malformed_response")
    assert result.charged_tokens == budget.usage.charged_tokens == 26
    assert [(r.status, r.error_code, r.charged_tokens) for r in records] == [("error", "malformed_response", 26)]


def test_a_cancel_during_the_row_writes_still_writes_them_and_lets_the_same_id_retry():
    import threading
    import time

    records = []
    started = threading.Event()

    def slow_sink(record):
        started.set()
        time.sleep(0.3)
        records.append(record)

    from tracex.core.model_contracts import Usage

    ok = ProviderOutput("answer", Usage(input_tokens=4, output_tokens=4, total_tokens=8))
    # Two dispatched attempts, so two rows have to be written even though the caller cancels in the first.
    model_gateway, _ = gateway(usage_sink=slow_sink, generate=AsyncMock(side_effect=[_outage(503), ok, ok]))
    budget = ReviewBudget(12, 24_000)
    request_id = uuid4()

    async def scenario():
        task = asyncio.ensure_future(model_gateway.generate(CONNECTION, request(), budget, request_id))
        while not started.is_set():
            await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        # Wait on the rows themselves, not on a fixed sleep, so a loaded machine cannot fail the test.
        deadline = asyncio.get_running_loop().time() + 10
        while len(records) < 2 and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.02)
        assert len(records) == 2
        return await model_gateway.generate(CONNECTION, request(), budget, request_id)

    retry = asyncio.run(scenario())
    assert retry.error is None or retry.error.code != "duplicate_request"
    assert retry.status == "completed"
    assert len(records) == 3


def test_migration_0012_refuses_a_model_usage_table_that_has_rows():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).parents[1] / "migrations" / "versions" / "0012_model_usage_call_fields.py"
    spec = importlib.util.spec_from_file_location("m0012", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    executed = []
    bind = Mock()
    bind.execute.return_value.scalar_one.return_value = 3
    module.op = Mock(get_bind=Mock(return_value=bind), execute=executed.append)
    with pytest.raises(RuntimeError, match="empty model_usage"):
        module.upgrade()
    assert executed == []
    bind.execute.return_value.scalar_one.return_value = 0
    module.upgrade()
    assert executed
