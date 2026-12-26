"""A worker that is asked to stop stops claiming work, and an idle one stops at once instead of finishing its sleep."""

from __future__ import annotations

import logging
import os
import signal
import socket
import threading
import time
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import text
from tests.conftest import TOOL_ROOT
from tests.test_api_flow import env, setup_project, zip_bytes  # noqa: F401  the API world the run-once case drives

from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.infrastructure.jobs import leases
from tracex.worker import main as worker


def test_sigterm_asks_the_worker_to_stop() -> None:
    worker._shutdown.clear()
    previous = signal.signal(signal.SIGTERM, worker.request_shutdown)
    try:
        os.kill(os.getpid(), signal.SIGTERM)
        assert worker._shutdown.wait(5.0), "SIGTERM did not reach the worker"
    finally:
        signal.signal(signal.SIGTERM, previous)
        worker._shutdown.clear()


def test_a_worker_without_its_analyzer_root_exits_naming_the_setting(monkeypatch) -> None:
    """TX-034: a worker missing TRACEX_ANALYZER_TOOL_ROOT started, claimed, failed, and did it again every 5 seconds.

    The container stayed up and the job's lease was renewed by the same worker that could never run it. A missing
    setting is not transient, so the process refuses to start and says which one.
    """
    # Through main(), not the helper: a test that called require_configuration directly would still pass if main()
    # stopped calling it, which is the half of this that can regress unnoticed.
    for name in ("install_safe_excepthooks", "configure_logging"):
        monkeypatch.setattr(worker, name, lambda *_a, **_k: None)
    monkeypatch.setattr(worker, "get_settings", lambda: Settings(analyzer_tool_root=None))
    with pytest.raises(SystemExit) as exited:
        worker.main()
    assert "TRACEX_ANALYZER_TOOL_ROOT" in str(exited.value.code)
    worker.require_configuration(Settings(analyzer_tool_root=TOOL_ROOT))  # a configured worker starts


def test_a_transient_claim_fault_is_retried_instead_of_ending_the_worker() -> None:
    """The loop keeps its retry: a database that hiccuped is not a worker that must exit."""
    worker._shutdown.clear()
    calls: list[int] = []

    def once(*_a: object, **_k: object) -> None:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("the database went away for a moment")
        worker._shutdown.set()
        return None

    worker.serve(None, None, None, None, "w1", once=once)  # type: ignore[arg-type]
    assert len(calls) == 2
    worker._shutdown.clear()


def test_a_worker_asked_to_stop_claims_nothing_more() -> None:
    worker._shutdown.clear()
    claims: list[int] = []

    def once(*_a: object, **_k: object) -> str:
        claims.append(1)
        if len(claims) == 2:
            worker._shutdown.set()  # what the signal handler does, from inside the loop
        return "completed"

    worker.serve(None, None, None, None, "w1", once=once)  # type: ignore[arg-type]
    assert len(claims) == 2
    time.sleep(0.05)
    assert len(claims) == 2, "the worker claimed another job after it was asked to stop"
    worker._shutdown.clear()


def test_an_idle_worker_stops_without_waiting_out_its_sleep() -> None:
    worker._shutdown.clear()
    started = time.monotonic()

    def once(*_a: object, **_k: object) -> None:
        return None  # an empty queue

    timer = threading.Timer(0.1, worker._shutdown.set)
    timer.daemon = True  # a timer nobody waits for must not be able to hold the interpreter open
    timer.start()
    try:
        worker.serve(None, None, None, None, "w1", once=once)  # type: ignore[arg-type]
    finally:
        timer.cancel()
        timer.join()  # cancel does not wait: the thread is still there until it has noticed
    assert time.monotonic() - started < 1.5, "an idle worker slept through the request to stop"
    worker._shutdown.clear()


def test_the_worker_that_holds_a_claim_is_the_process_not_just_its_host() -> None:
    """``jobs.leased_by`` has to tell two workers on one host apart."""
    identity = worker.worker_identity()
    assert identity.startswith(socket.gethostname())
    assert identity.endswith(f":{os.getpid()}")
    assert identity != socket.gethostname()


def test_a_lost_claim_is_one_info_line_naming_the_run_and_no_backoff(caplog) -> None:
    """A claim that lapsed before the attempt used it is a race lost, not a fault.

    It reached the loop's generic handler, which logged it at ERROR with a traceback and then waited five seconds, so a
    normal outcome read as a broken worker in the log and idled a worker that had nothing to back off from. The line
    names the job, because the loop is the last place that knows which run it was for.
    """
    worker._shutdown.clear()
    job_id = uuid.uuid4()
    calls: list[int] = []

    def once(*_a: object, **_k: object) -> None:
        calls.append(1)
        if len(calls) == 1:
            raise leases.StaleLease("the claim was lost while this attempt was working", job_id=job_id)
        worker._shutdown.set()
        return None

    caplog.set_level(logging.INFO)
    started = time.monotonic()
    worker.serve(None, None, None, None, "w1", once=once)  # type: ignore[arg-type]
    elapsed = time.monotonic() - started
    worker._shutdown.clear()

    errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert errors == [], f"a lost claim was logged as a failure: {[r.getMessage() for r in errors]}"
    line = next(r for r in caplog.records if "lost its claim" in r.getMessage())
    assert line.levelno == logging.INFO
    assert line.exc_info is None, "a race that was lost is not a traceback"
    assert str(job_id) in line.getMessage(), "the line does not name the run"
    assert elapsed < 4.9, f"the worker waited {elapsed:.1f}s after a lost claim; it should claim again at once"


def test_a_claim_lost_inside_the_attempt_carries_its_job_out(env, monkeypatch, tmp_path) -> None:  # noqa: F811
    """The attempt attaches the job id to the StaleLease it lets out, so the loop can name the run.

    The loop that catches it has no job in scope, and the per-job log context is cleared in the attempt's own
    ``finally`` before the exception reaches the loop. This is the half that carries the id; the case above is the
    half that logs it.
    """
    eng, store, login = env
    cl, h = login("a")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    assert cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid},
                   headers={**h, "Idempotency-Key": "lost-claim-1"}).status_code == 202

    def lost(*_args: object, **_kwargs: object) -> None:
        raise leases.StaleLease("the claim was lost while this attempt was working")

    monkeypatch.setattr(worker, "process_job", lost)
    with pytest.raises(leases.StaleLease) as refused:
        worker.run_once(eng, Settings(analyzer_tool_root=TOOL_ROOT), load_limits(), store, "w1",
                        now=lambda: datetime(2026, 1, 1, tzinfo=UTC))
    assert refused.value.job_id is not None, "the attempt did not name the job the lost claim was for"
    with eng.connect() as c:
        assert str(c.execute(text("SELECT id FROM jobs")).scalar_one()) == str(refused.value.job_id)
