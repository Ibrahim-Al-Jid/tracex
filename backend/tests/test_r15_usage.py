"""R1.5 defect M9: usage accounting that cannot be written stops the review's budget, and the stop survives a restore."""
from __future__ import annotations

import asyncio
import uuid

from tests.test_model_usage import CONNECTION, _gateway, _request

from tracex.intelligence.models.budget import ReviewBudget


class _Sink:
    def __init__(self, failures: int) -> None:
        self.failures, self.calls, self.written = failures, 0, []

    def __call__(self, record) -> None:  # type: ignore[no-untyped-def]
        self.calls += 1
        if self.calls <= self.failures:
            raise RuntimeError("database unavailable")
        self.written.append(record)


def test_a_usage_write_that_keeps_failing_stops_the_budget() -> None:
    sink = _Sink(failures=10**6)
    gw, _ = _gateway(sink=sink)
    budget = gw.new_budget()
    asyncio.run(gw.generate(CONNECTION, _request(), budget, uuid.uuid4()))
    assert sink.calls == 3 and budget.stopped and budget.exhausted


def test_a_transient_usage_write_failure_is_retried_and_does_not_stop_the_budget() -> None:
    sink = _Sink(failures=2)
    gw, _ = _gateway(sink=sink)
    budget = gw.new_budget()
    asyncio.run(gw.generate(CONNECTION, _request(), budget, uuid.uuid4()))
    assert len(sink.written) == 1 and not budget.stopped


def test_the_hard_stop_is_carried_across_a_restore() -> None:
    b = ReviewBudget(12, 24000)
    b.restore(1, 100, stopped=True)
    assert b.stopped and b.exhausted
    fresh = ReviewBudget(12, 24000)
    fresh.restore(1, 100)
    assert not fresh.stopped
