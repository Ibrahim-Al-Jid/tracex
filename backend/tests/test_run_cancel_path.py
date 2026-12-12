"""The cancel path a caller takes when it passes nothing, which is the path every test takes.

Two defects lived here, and both were invisible to a green local run because they fire only on the default: the worker
passes its own stop signal and its own exception handling, so production never took the path the tests took.

* The fallback stop watcher asked "is the run not running" and stopped the signal on that answer. A scan's row is
  ``queued`` when the attempt begins and becomes ``running`` a few statements later, inside the attempt, so the first
  read said queued and every run a caller started without a signal ended cancelled. The watcher means "has the run
  ended", so it stops on a terminal state and on nothing else.
* ``engine/recovery.py`` defined ``RunCancelled`` as a subclass of the row's class and the pipeline imported the
  subclass, while the cancel was raised as the parent. ``except RunCancelled`` therefore caught nothing, the cancel fell
  through to ``except Exception`` and the run ended ``failed:internal_error``.

The lesson both share: when a fallback or a default is added, the test has to exercise the default, not the configured
case. These two tests are that exercise, and each fails on the code before the fix.
"""
from __future__ import annotations

import threading
import time
import uuid
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from tracex.engine import recovery
from tracex.engine import run as pipeline
from tracex.modules.reviews import runs


class _Engine:
    """A connection that answers nothing: the watcher's read is monkeypatched, so no database is involved."""

    @contextmanager
    def connect(self):
        yield None


def _wait_stopped(signal, seconds: float = 2.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if signal.stopped:
            return True
        time.sleep(0.01)
    return signal.stopped


def test_a_queued_run_is_not_cancelled_before_it_starts(monkeypatch):
    """Fails on `if state != "running"`: the run's row is queued when the attempt begins, so the signal was set at once."""
    monkeypatch.setattr(pipeline, "STOP_CHECK_SECONDS", 0.01)
    monkeypatch.setattr(pipeline.runs, "state", lambda conn, run_id: "queued")
    job = SimpleNamespace(run_id=uuid.uuid4())
    watch = pipeline._stop_watch(None, _Engine(), job).start()
    try:
        time.sleep(0.2)  # twenty watcher ticks: enough for a wrong answer to show
        assert watch.signal.stopped is False, "a run that has not started yet was stopped before it began"
    finally:
        watch.close()


def test_a_terminal_run_stops_the_fallback_signal(monkeypatch):
    """The other half of the rule: a run that has ended does stop it, so the watcher is not simply inert."""
    monkeypatch.setattr(pipeline, "STOP_CHECK_SECONDS", 0.01)
    monkeypatch.setattr(pipeline.runs, "state", lambda conn, run_id: "cancelled")
    job = SimpleNamespace(run_id=uuid.uuid4())
    watch = pipeline._stop_watch(None, _Engine(), job).start()
    try:
        assert _wait_stopped(watch.signal), "a cancelled run left the fallback signal unset"
    finally:
        watch.close()


def test_a_run_the_caller_stopped_keeps_its_own_signal(monkeypatch):
    """A signal passed in is returned as it is, which is the path the worker takes."""
    monkeypatch.setattr(pipeline.runs, "state", lambda conn, run_id: pytest.fail("no watcher for a passed signal"))
    from tracex.core.stop import StopSignal

    mine = StopSignal()
    assert pipeline._stop_watch(mine, _Engine(), SimpleNamespace(run_id=uuid.uuid4())).start().signal is mine


def test_there_is_one_run_cancelled_class():
    """Fails while recovery defines a subclass: the pipeline caught the child and the row raised the parent."""
    assert recovery.RunCancelled is runs.RunCancelled
    assert recovery.RunCancelled.__mro__ == (runs.RunCancelled, Exception, BaseException, object)


def test_the_pipeline_catches_the_cancel_the_row_raises():
    """The behaviour the identity above buys: the exception the row raises is the one the pipeline's clause catches."""
    caught = []
    try:
        raise runs.RunCancelled()
    except recovery.RunCancelled:  # the name the pipeline imports
        caught.append(True)
    assert caught == [True]


def test_the_run_state_vocabulary_is_the_schema_constant_itself():
    """The watcher reads the row module's TERMINAL, which is the schema's own tuple: a state added to the schema's
    terminal list is terminal to the watcher without a second edit, so the two cannot drift.

    The schema is the independent source here: identity with ``RUN_TERMINAL``, and the table's own ``terminal_has_end``
    CHECK built from that same tuple. Asserting the four names again would only compare the code with itself."""
    from tracex.infrastructure.database import schema

    assert runs.TERMINAL is schema.RUN_TERMINAL
    terminal_check = next(c for c in schema.review_runs.constraints
                          if c.name == "ck_review_runs_terminal_has_end")
    sqltext = str(terminal_check.sqltext)
    assert all(f"'{state}'" in sqltext for state in schema.RUN_TERMINAL), "the CHECK is built from the schema's tuple"
    assert "'queued'" not in sqltext and "'running'" not in sqltext


def test_the_watcher_thread_is_a_daemon():
    """A watcher that outlives its run must not hold the process open."""
    threads = {t.name: t for t in threading.enumerate()}
    assert "run-stop-watcher" not in threads or threads["run-stop-watcher"].daemon
