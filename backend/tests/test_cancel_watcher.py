"""A cancel reaches a model call that is already in flight.

``run_task`` hands its ``asyncio.Event`` to the gateway, which checks it before every dispatch and races the call
against it. The two call sites in ``reviews/analysis.py`` each passed a fresh ``Event()`` that nobody set, so a stop
during a call was not seen until the provider answered or the deadline passed: the run stayed running and the tokens
kept being charged.
"""
from __future__ import annotations

import asyncio
import time

from tracex.engine.stages import specialist as analysis
from tracex.intelligence.agents.runtime import TaskOutcome


class _BlockingTask:
    """A stand-in for the gateway: it waits until the event is set, the way a provider call in flight does."""

    def __init__(self) -> None:
        self.saw_set = False

    async def __call__(self, *args, **kwargs) -> TaskOutcome:
        cancelled = args[-1] if args else kwargs.get("cancelled")  # the helper passes it positionally
        for _ in range(400):  # up to four seconds: longer than the test is allowed to take
            if cancelled is not None and cancelled.is_set():
                self.saw_set = True
                return TaskOutcome("cancelled", None, "failed")
            await asyncio.sleep(0.01)
        return TaskOutcome("completed", None, "ok")


def test_a_stop_that_flips_mid_call_cancels_it_quickly(monkeypatch) -> None:
    fake = _BlockingTask()
    monkeypatch.setattr(analysis, "run_task", fake)
    started = time.monotonic()
    outcome = asyncio.run(analysis._watched_run(None, None, None, "", None, None, lambda: time.monotonic() - started > 0.1))
    assert outcome.state == "cancelled" and fake.saw_set
    assert time.monotonic() - started < 2, "the cancel must land during the call, not after the provider answers"


def test_a_run_with_no_stop_completes(monkeypatch) -> None:
    fake = _BlockingTask()
    monkeypatch.setattr(analysis, "run_task", fake)
    outcome = asyncio.run(analysis._watched_run(None, None, None, "", None, None, lambda: False))
    assert outcome.state == "completed" and not fake.saw_set


def test_the_watcher_is_cancelled_with_the_task(monkeypatch) -> None:
    """No watcher may outlive its call: a leaked one would poll the database for the rest of the run."""
    monkeypatch.setattr(analysis, "run_task", _BlockingTask())

    async def run() -> int:
        await analysis._watched_run(None, None, None, "", None, None, lambda: False)
        return len([t for t in asyncio.all_tasks() if t is not asyncio.current_task()])

    assert asyncio.run(run()) == 0


def test_a_stop_check_that_raises_is_not_a_stop(monkeypatch) -> None:
    """The check is a database read: one transient error must not kill the watcher and take a model answer that already
    came back with it, which is what an unguarded `should_stop()` in the watcher task did."""
    fake = _BlockingTask()
    monkeypatch.setattr(analysis, "run_task", fake)

    def broken() -> bool:
        raise RuntimeError("the database went away")

    started = time.monotonic()
    outcome = asyncio.run(analysis._watched_run(None, None, None, "", None, None, broken))
    assert outcome.state == "completed"
    assert time.monotonic() - started < 6
