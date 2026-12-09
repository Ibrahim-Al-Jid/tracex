"""The lease renewal survives a transient database error; only a lost claim ends it.

Returning on any exception used to end the renewal for the rest of the run, so one bad answer from the database lapsed
the lease, another worker legitimately reclaimed the job and ran it again, and this worker kept working on it too.
"""
from __future__ import annotations

import contextlib
import threading
import time
from datetime import UTC, datetime
from types import SimpleNamespace

from tracex.infrastructure.jobs import leases
from tracex.worker import main as worker


class _Engine:
    def begin(self):
        return contextlib.nullcontext()


def _lease(**kwargs):
    return SimpleNamespace(job_id="job-1", **kwargs)


def test_a_transient_error_is_retried_and_a_lost_claim_ends_the_renewal(monkeypatch):
    """Fails against `except Exception: return`: the renewal stopped at the first transient error and the lease lapsed
    while the run was still working."""
    calls: list[int] = []

    def heartbeat(conn, job, now, seconds):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("connection reset by peer")  # transient: the next renewal must still happen
        raise leases.StaleLease("the claim moved on")  # terminal: this worker no longer owns the job

    monkeypatch.setattr(worker.leases, "heartbeat", heartbeat)
    worker.keep_the_lease(_Engine(), _lease(), SimpleNamespace(lease_seconds=1), lambda: None, threading.Event(), 0.01)
    assert len(calls) == 2, "the renewal must survive the transient error and stop only on the lost claim"


def test_a_database_that_stays_down_is_retried_until_the_run_ends(monkeypatch):
    calls: list[int] = []
    stop = threading.Event()

    def heartbeat(conn, job, now, seconds):
        calls.append(1)
        if len(calls) == 3:
            stop.set()  # the run finished while the database was still failing
        raise RuntimeError("still down")

    monkeypatch.setattr(worker.leases, "heartbeat", heartbeat)
    worker.keep_the_lease(_Engine(), _lease(), SimpleNamespace(lease_seconds=1), lambda: None, stop, 0.01)
    assert len(calls) == 3


def test_a_cancelled_run_reaches_the_attempt_through_the_heartbeat(monkeypatch):
    """Fails if ``on_cancelled=cancel.stop`` is deleted from the heartbeat's call in ``run_once``.

    The heartbeat is the process's one timed reader of the database, so it is where a cancel written by the API process
    is found. Deleting the argument leaves every other test in the suite green: the heartbeat still renews the lease,
    and the attempt runs to the end of a run nobody wants any more.
    """
    job = SimpleNamespace(job_id="job-1", queued_at=datetime.now(UTC), origin_request_id="req-1", attempt=1)
    monkeypatch.setattr(worker.leases, "claim_next", lambda conn, worker_id, now, seconds: job)
    monkeypatch.setattr(worker.leases, "renewal_interval", lambda *_: 0.01)
    monkeypatch.setattr(worker.leases, "heartbeat", lambda *a, **k: None)
    monkeypatch.setattr(worker, "is_cancelled", lambda conn, claimed: True)
    seen: dict[str, bool] = {}

    def process(attempt):
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and not attempt.stop_signal.stopped:
            time.sleep(0.01)
        seen["stopped"] = attempt.stop_signal.stopped
        return "cancelled" if attempt.stop_signal.stopped else "ran to the end"

    monkeypatch.setattr(worker, "process_job", process)
    settings = SimpleNamespace(analyzer_tool_root="/tmp", analyzer_parallelism=1, tool_cache_enabled=False)
    limits = SimpleNamespace(lease_seconds=1, heartbeat_stale_seconds=1, queue_age_alert_seconds=3600)
    assert worker.run_once(_Engine(), settings, limits, object(), "w1") == "cancelled"
    assert seen["stopped"] is True
