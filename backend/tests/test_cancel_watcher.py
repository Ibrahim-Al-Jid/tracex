"""A cancel reaches a model call that is already in flight, and nothing polls a database to find it.

``run_task`` hands its ``asyncio.Event`` to the gateway, which checks it before every dispatch and races the call
against it. The two call sites in the specialist and validation stages each passed a fresh ``Event()`` that nobody set,
so a stop during a call was not seen until the provider answered or the deadline passed: the run stayed running and the
tokens kept being charged.

The watcher that sets it used to ask the run's own row once a second, from inside the call. It now waits on the run's
stop signal, which the worker's lease heartbeat fills on the transaction it already opens. These tests hold that
arrangement: a stop set from another thread lands during the call, a signal that is never set lets the call finish, and
no watcher outlives the call it belongs to.
"""
from __future__ import annotations

import asyncio
import threading
import time

import pytest

from tracex.agents.runtime import TaskOutcome
from tracex.core.stop import StopSignal
from tracex.engine import run as pipeline
from tracex.engine.stages import specialist as analysis


class _BlockingTask:
    """A stand-in for the gateway: it waits until the event is set, the way a provider call in flight does."""

    def __init__(self) -> None:
        self.saw_set = False

    async def __call__(self, *args, **kwargs) -> TaskOutcome:
        cancelled = args[-1] if args else kwargs.get("cancelled")  # the helper passes it positionally
        for _ in range(150):  # up to 1.5 seconds: longer than the test is allowed to take
            if cancelled is not None and cancelled.is_set():
                self.saw_set = True
                return TaskOutcome("cancelled", None, "failed")
            await asyncio.sleep(0.01)
        return TaskOutcome("completed", None, "ok")


def test_a_stop_from_another_thread_lands_during_the_call(monkeypatch) -> None:
    """The heartbeat thread sets the signal; the call is waiting on it in its own event loop."""
    fake = _BlockingTask()
    monkeypatch.setattr(analysis, "run_task", fake)
    signal = StopSignal()
    threading.Timer(0.1, signal.stop).start()
    started = time.monotonic()
    outcome = asyncio.run(analysis._watched_run(None, None, None, "", None, None, signal))
    assert outcome.state == "cancelled" and fake.saw_set
    assert time.monotonic() - started < 2, "the cancel must land during the call, not after the provider answers"


def test_a_signal_already_set_cancels_before_the_first_dispatch(monkeypatch) -> None:
    fake = _BlockingTask()
    monkeypatch.setattr(analysis, "run_task", fake)
    signal = StopSignal()
    signal.stop()
    outcome = asyncio.run(analysis._watched_run(None, None, None, "", None, None, signal))
    assert outcome.state == "cancelled" and fake.saw_set


def test_a_run_that_is_not_stopped_completes(monkeypatch) -> None:
    fake = _BlockingTask()
    monkeypatch.setattr(analysis, "run_task", fake)
    outcome = asyncio.run(analysis._watched_run(None, None, None, "", None, None, StopSignal()))
    assert outcome.state == "completed" and not fake.saw_set


def test_no_signal_means_no_watcher_and_the_call_runs_to_its_own_end(monkeypatch) -> None:
    """A caller that supplies no signal gets no watcher at all: nothing to poll, nothing to leak."""
    fake = _BlockingTask()
    monkeypatch.setattr(analysis, "run_task", fake)

    async def run() -> tuple[TaskOutcome, int]:
        outcome = await analysis._watched_run(None, None, None, "", None, None, None)
        return outcome, len([t for t in asyncio.all_tasks() if t is not asyncio.current_task()])

    outcome, left = asyncio.run(run())
    assert outcome.state == "completed" and left == 0


def test_the_watcher_is_cancelled_with_the_call(monkeypatch) -> None:
    """No watcher may outlive its call: a leaked one would keep a reference to a loop that is gone."""
    monkeypatch.setattr(analysis, "run_task", _BlockingTask())

    async def run() -> int:
        await analysis._watched_run(None, None, None, "", None, None, StopSignal())
        return len([t for t in asyncio.all_tasks() if t is not asyncio.current_task()])

    assert asyncio.run(run()) == 0


class _NoDatabase:
    """An engine whose every connection fails, which is a database that went away for one read."""

    def connect(self):  # noqa: ANN201 - the shape the pipeline uses
        raise RuntimeError("the database went away")


def test_a_stop_check_that_cannot_answer_is_not_a_stop(monkeypatch) -> None:
    """The fallback watcher reads the run's row; a read that fails must not end the run it is watching."""
    job = type("Job", (), {"run_id": "r"})()
    signal = pipeline._stop_signal_for(None, _NoDatabase(), job)  # type: ignore[arg-type]
    time.sleep(0.2)
    assert signal.stopped is False
    signal.stop()  # ends the watcher thread


def test_a_supplied_signal_is_the_one_the_pipeline_uses() -> None:
    """The worker's own signal is handed straight through: the pipeline starts no watcher of its own."""
    mine = StopSignal()
    assert pipeline._stop_signal_for(mine, _NoDatabase(), None) is mine  # type: ignore[arg-type]


def test_the_signal_wakes_every_waiter(monkeypatch) -> None:
    """Two loops can wait on one signal, which is what a parallel tool and a model call would do."""
    signal = StopSignal()
    seen: list[int] = []

    async def waiter(n: int) -> None:
        await signal.wait()
        seen.append(n)

    async def run() -> None:
        tasks = [asyncio.create_task(waiter(n)) for n in (1, 2)]
        await asyncio.sleep(0.05)
        signal.stop()
        await asyncio.gather(*tasks)

    asyncio.run(run())
    assert sorted(seen) == [1, 2]


@pytest.mark.parametrize("stop_first", [True, False])
def test_waiting_on_a_signal_that_is_already_set_returns_at_once(stop_first: bool) -> None:
    signal = StopSignal()
    if stop_first:
        signal.stop()

    async def run() -> bool:
        if not stop_first:
            signal.stop()
        await asyncio.wait_for(signal.wait(), timeout=1.0)
        return signal.stopped

    assert asyncio.run(run()) is True
