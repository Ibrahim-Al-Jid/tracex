"""The lease renewal survives a transient database error; only a lost claim ends it.

Returning on any exception used to end the renewal for the rest of the run, so one bad answer from the database lapsed
the lease, another worker legitimately reclaimed the job and ran it again, and this worker kept working on it too.
"""
from __future__ import annotations

import contextlib
import threading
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
