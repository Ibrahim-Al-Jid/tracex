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
import contextlib
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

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


class _Engine:
    """An engine whose reads all answer the same thing: a connection the watcher only opens and closes."""

    def connect(self):  # noqa: ANN201 - the shape the pipeline uses
        return contextlib.nullcontext()


class _DeadEngine:
    """An engine that cannot even open a transaction, which is the attempt failing before any stage runs."""

    def connect(self):  # noqa: ANN201 - the shape the pipeline uses
        raise RuntimeError("the database went away")

    def begin(self):  # noqa: ANN201 - the shape the pipeline uses
        raise RuntimeError("the database went away")


def _job() -> SimpleNamespace:
    return SimpleNamespace(run_id="r")


def _watcher_threads() -> list[threading.Thread]:
    """The watcher threads alive right now. Named, so a straggler from another test cannot be mistaken for this one."""
    return [t for t in threading.enumerate() if t.name == "run-stop-watcher"]


def test_a_stop_check_that_cannot_answer_is_not_a_stop() -> None:
    """The fallback watcher reads the run's row; a read that fails must not end the run it is watching."""
    with pipeline._stop_watch(None, _NoDatabase(), _job()) as watch:
        time.sleep(0.2)
        assert watch.signal.stopped is False


def test_a_supplied_signal_is_the_one_the_pipeline_uses() -> None:
    """The worker's own signal is handed straight through: the pipeline starts no watcher of its own."""
    mine = StopSignal()
    with pipeline._stop_watch(mine, _NoDatabase(), None) as watch:
        assert watch.signal is mine
        assert _watcher_threads() == [], "a signal the caller owns already has a thread filling it"


def test_closing_the_watch_ends_the_thread() -> None:
    """The owner's close is the mechanism, so it has to leave the thread gone and not merely told to go."""
    watch = pipeline._stop_watch(None, _NoDatabase(), _job()).start()
    assert len(_watcher_threads()) == 1
    watch.close()
    assert _watcher_threads() == [], "the watcher outlived the watch that owned it"
    watch.close()  # idempotent: a second close is not a failure


def test_the_wait_is_the_signal_and_not_a_sleep(monkeypatch) -> None:
    """A stop ends the wait at once. With a sleep it would wait out the interval, which is the whole tick of latency."""
    monkeypatch.setattr(pipeline, "STOP_CHECK_SECONDS", 30.0)
    monkeypatch.setattr(pipeline.runs, "state", lambda conn, run_id: "running")
    watch = pipeline._stop_watch(None, _Engine(), _job()).start()
    try:
        time.sleep(0.1)  # let the first read finish and the thread reach its wait
        started = time.monotonic()
        watch.close()
        assert time.monotonic() - started < 1.0, "the watcher waited out its interval instead of waking on the stop"
    finally:
        watch.close()


def test_wait_stopped_answers_whether_a_stop_arrived() -> None:
    signal = StopSignal()
    threading.Timer(0.05, signal.stop).start()
    assert signal.wait_stopped(5.0) is True
    assert StopSignal().wait_stopped(0.05) is False


def test_the_attempt_ends_its_watch_when_it_raises(monkeypatch) -> None:
    """The owner's exit path is a ``finally``, so an attempt that raises leaves no thread reading a run nobody finishes."""
    monkeypatch.setattr(pipeline, "require_valid", lambda reg: (_ for _ in ()).throw(RuntimeError("the registry is bad")))
    attempt = SimpleNamespace(engine=_DeadEngine(), job=_job(), store=None, reg=None,
                              limits=SimpleNamespace(analyzer_tasks_per_review=1), tool_root=Path("/tmp"), now=None,
                              specialists=None, clock=None, seam_for=None, parallelism=1, tool_cache=False,
                              should_stop=None, stop=None)
    with pytest.raises(RuntimeError):
        pipeline.process_job(attempt)
    assert _watcher_threads() == [], "the attempt raised and left its watcher running"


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


def test_a_watcher_nobody_stops_does_not_hold_the_process_open(tmp_path) -> None:
    """The thread is a daemon, so a caller that closes nothing still lets the interpreter exit.

    Closing the watch is how a watcher ends; this is what happens when nobody does. It runs in an interpreter of its
    own, because the property is about that interpreter exiting: a non-daemon thread in this loop keeps it alive for
    as long as it polls, and the process that will not die is worse than the thread that should not exist.
    """
    source = Path(__file__).resolve().parents[1] / "src"
    script = (
        "import threading, time\n"
        "from tracex.engine import run as pipeline\n"
        "class Dead:\n"
        "    def connect(self):\n"
        "        raise RuntimeError('gone')\n"
        "job = type('Job', (), {'run_id': 'r'})()\n"
        "pipeline._stop_watch(None, Dead(), job).start()\n"
        "time.sleep(0.2)\n"
        "print('watchers:', [t.daemon for t in threading.enumerate() if t.name == 'run-stop-watcher'])\n"
    )
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=30,
                          env={"PATH": "/usr/bin:/bin:/usr/local/bin", "PYTHONPATH": str(source),
                               "HOME": str(tmp_path)})
    assert done.returncode == 0, done.stderr
    assert "watchers: [True]" in done.stdout, done.stdout


def test_a_stop_check_that_keeps_failing_complains_once_not_once_a_second(caplog) -> None:
    """A database that went away must not cost a traceback a second for the life of the process."""
    job = _job()
    with caplog.at_level("WARNING", logger="tracex.engine.run"), pipeline._stop_watch(None, _NoDatabase(), job) as watch:
        time.sleep(2.5)
        assert watch.signal.stopped is False
    complaints = [record for record in caplog.records if "stop check failed" in record.getMessage()]
    assert len(complaints) <= 2, f"{len(complaints)} tracebacks in 2.5 seconds"


def test_a_run_whose_row_is_gone_stops_the_watcher() -> None:
    """A run that no longer exists can never reach a terminal state, so watching it is work with no answer."""
    from sqlalchemy.exc import NoResultFound

    class Gone:
        def connect(self):  # noqa: ANN201 - the shape the pipeline uses
            raise NoResultFound("no row")

    with pipeline._stop_watch(None, Gone(), _job()) as watch:
        for _ in range(50):
            if watch.signal.stopped:
                break
            time.sleep(0.05)
        assert watch.signal.stopped, "the watcher kept polling a run that does not exist"
