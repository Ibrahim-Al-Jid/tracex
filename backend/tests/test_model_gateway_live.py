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

A free endpoint is a shared pool, so it answers 429 while other people are using it. That is not a
regression and the check waits it out: a rate-limited generation is tried again, with the same
growing pause, for up to a minute in total, and only then fails. A real failure is not rate-limited
and fails on the first answer.
"""

from __future__ import annotations

import asyncio
import os
import threading
import time
from collections.abc import Callable
from unittest.mock import Mock
from uuid import uuid4

import pytest

from tracex.agents.models.gateway import ModelGateway, create_gateway
from tracex.agents.models.providers import (
    AnthropicProvider,
    GeminiProvider,
    OpenAIProvider,
    OpenRouterProvider,
)
from tracex.agents.models.selector import ModelSelector, ProviderProfile
from tracex.core.limits import load_limits
from tracex.core.model_connections import ModelConnection, ModelUsageRecord
from tracex.core.model_contracts import GATEWAY_ERROR_MESSAGES, OUTAGE_CODES, GenerationRequest, GenerationResponse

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
    # A reasoning model spends part of the ceiling on reasoning before it writes anything: at 16 tokens the free
    # Nvidia endpoint answered empty content with finish_reason=length, which the gateway rightly reads as a malformed
    # response. The ceiling leaves room for the thinking and the word, so the live cases exercise generation rather
    # than the ceiling.
    # The model comes from the same selector the gateway is built with, not from the committed catalogue, so a run that
    # swaps one in through TRACEX_TEST_OPENROUTER_MODEL names the swapped model. A request naming the catalogue's model
    # while the selector holds the override is a KeyError and an invalid_request, which would have broken the free
    # endpoint this file exists to exercise. Skip-gated without provider keys, so it was never red either way.
    return GenerationRequest.model_validate({
        "provider": provider,
        "model": next(iter(_selector(provider).profiles[provider].models)),
        "messages": [{"role": "user", "content": "Reply with the single word: ok"}],
        "max_output_tokens": 256, **overrides,
    })


#: How long a live check waits out a shared free pool's rate limit, and how long it sleeps first. The pool refills in
#: seconds to tens of seconds; a minute of waiting separates contention from a regression without hiding one.
RATE_LIMIT_WAIT_SECONDS = 60.0
RATE_LIMIT_FIRST_SLEEP = 2.0


def _call_that_waits_out_a_rate_limit(provider: str, key: str, *, build=_gateway,
                                      sleep: Callable[[float], None] = time.sleep,
                                      monotonic: Callable[[], float] = time.monotonic):
    """One generation, tried again while the provider is rate limiting, up to a minute in total.

    Each attempt gets its own budget, request id and usage records, so what the caller asserts on is one real call and
    not a mixture of a refused one and a completed one. The returned gateway, connection, budget and request id are
    the ones the completed attempt used, which is what the duplicate check needs.

    The clock is this function's own, taken as arguments rather than read from the module: the run this wait belongs to
    has a stop-check watcher thread that sleeps a second per tick, so a caller that patched ``time.sleep`` process-wide
    to record what the wait slept would also record the watcher's sleeps and read a wait of one pause as a wait of two.
    """
    deadline = monotonic() + RATE_LIMIT_WAIT_SECONDS
    delay = RATE_LIMIT_FIRST_SLEEP
    while True:
        records: list[ModelUsageRecord] = []
        model_gateway = build(provider, key, records)
        budget = model_gateway.new_budget()
        request_id = uuid4()
        connection = ModelConnection(provider, "secret://test", "ready")
        result = asyncio.run(model_gateway.generate(connection, _prompt(provider), budget, request_id))
        rate_limited = result.error is not None and result.error.code == "rate_limited"
        if not rate_limited or monotonic() + delay > deadline:
            return model_gateway, connection, budget, request_id, result, records
        sleep(delay)
        delay = min(delay * 2, 30.0)


@pytest.mark.parametrize("provider", sorted(KEY_ENV))
def test_live_credential_verification(provider: str) -> None:
    key = _key(provider)
    result = asyncio.run(_gateway(provider, key).verify(ModelConnection(provider, "secret://test", "pending_verification")))
    assert key not in result.model_dump_json() and "secret://" not in result.model_dump_json()
    assert result.status == "ready", f"{provider} verification returned {result.status}: {result.message}"


@pytest.mark.parametrize("provider", sorted(KEY_ENV))
def test_live_generation_is_bounded_and_recorded(provider: str) -> None:
    key = _key(provider)
    _model_gateway, _connection, budget, request_id, result, records = _call_that_waits_out_a_rate_limit(provider, key)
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
    model_gateway, connection, budget, request_id, first, _records = _call_that_waits_out_a_rate_limit(provider, key)
    second = asyncio.run(model_gateway.generate(connection, _prompt(provider), budget, request_id))
    assert first.status == "completed", first.error
    assert second.error is not None and second.error.code == "duplicate_request"
    assert budget.usage.calls == 1


class _RateLimitBudget:
    pass


class _AnsweringGateway:
    """A gateway that hands out pre-built answers, one per attempt."""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)

    def new_budget(self):
        return _RateLimitBudget()

    async def generate(self, *_args):
        return self.outcomes.pop(0)


def _gateway_answering(outcomes):
    gateway = _AnsweringGateway(outcomes)  # one gateway, so the answers are handed out across attempts

    def build(_provider, _key, _records):
        return gateway

    return build


def _answer(code: str | None):
    if code is None:
        return GenerationResponse.model_validate({
            "provider": "openrouter", "model": "openai/gpt-5.4-mini", "status": "completed",
            "duration_seconds": 0.1, "content": "ok",
        })
    message, retryable = GATEWAY_ERROR_MESSAGES[code]
    payload = {"provider": "openrouter", "model": "openai/gpt-5.4-mini", "status": "error",
               "duration_seconds": 0.1, "error": {"code": code, "message": message, "retryable": retryable}}
    if code in OUTAGE_CODES:  # an outage answer always carries the marked static answer
        payload["fallback"] = {"reason": code, "message": message, "model_calls": 0, "charged_tokens": 0}
    return GenerationResponse.model_validate(payload)


def test_the_wait_ends_on_a_real_answer_and_gives_up_at_the_deadline() -> None:
    """The wait itself, checked without a provider: it retries a rate limit and stops on anything else.

    A live run cannot be asked to be rate limited on purpose, so this is where the rule is pinned: rate_limited is
    waited out and tried again, a real answer ends the wait, and the deadline ends it too rather than looping. The
    sleeps are the ones the wait itself took, because the clock is handed to it rather than patched into the module.
    """
    slept: list[float] = []
    clock = {"now": 0.0}

    def fake_sleep(seconds: float) -> None:
        slept.append(seconds)
        clock["now"] += seconds

    def fake_monotonic() -> float:
        return clock["now"]

    # A rate limit, then a real answer: the wait returns the answer, having slept once.
    result = _call_that_waits_out_a_rate_limit(
        "openrouter", "k", build=_gateway_answering([_answer("rate_limited"), _answer(None)]),
        sleep=fake_sleep, monotonic=fake_monotonic)[4]
    assert result.status == "completed" and slept == [RATE_LIMIT_FIRST_SLEEP]

    # Nothing but rate limits: the wait ends at the deadline and hands back the last answer.
    slept.clear()
    clock["now"] = 0.0
    result = _call_that_waits_out_a_rate_limit(
        "openrouter", "k", build=_gateway_answering([_answer("rate_limited")] * 20),
        sleep=fake_sleep, monotonic=fake_monotonic)[4]
    assert result.error is not None and result.error.code == "rate_limited"

    # A real failure is not waited out at all.
    slept.clear()
    clock["now"] = 0.0
    result = _call_that_waits_out_a_rate_limit(
        "openrouter", "k", build=_gateway_answering([_answer("provider_error"), _answer(None)]),
        sleep=fake_sleep, monotonic=fake_monotonic)[4]
    assert result.error is not None and result.error.code == "provider_error"
    assert slept == []


def test_a_sleep_another_thread_takes_is_not_counted_as_one_of_the_wait() -> None:
    """The wait's record holds its own sleeps: a second slept elsewhere in the process is not one of them.

    A run's stop-check watcher sleeps a second per tick on its own thread. When the wait's clock was the module's sleep
    patched process-wide, that thread's sleep landed in the same list and a wait of one pause read as two. The clock is
    the wait's own, so a stranger's sleep is invisible to it however many threads are awake.
    """
    slept: list[float] = []
    clock = {"now": 0.0}

    def fake_sleep(seconds: float) -> None:
        slept.append(seconds)
        clock["now"] += seconds

    def stranger() -> None:
        time.sleep(0.01)  # the real one, on another thread, exactly as the watcher's tick would be

    watcher = threading.Thread(target=stranger)
    watcher.start()
    watcher.join()

    result = _call_that_waits_out_a_rate_limit(
        "openrouter", "k", build=_gateway_answering([_answer("rate_limited"), _answer(None)]),
        sleep=fake_sleep, monotonic=lambda: clock["now"])[4]

    assert result.status == "completed"
    assert slept == [RATE_LIMIT_FIRST_SLEEP]
    assert sum(slept) <= RATE_LIMIT_WAIT_SECONDS
