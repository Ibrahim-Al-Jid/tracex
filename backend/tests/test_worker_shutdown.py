"""A worker that is asked to stop stops claiming work, and an idle one stops at once instead of finishing its sleep."""

from __future__ import annotations

import os
import signal
import socket
import threading
import time
from pathlib import Path

import pytest

from tracex.core.settings import Settings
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
    worker.require_configuration(Settings(analyzer_tool_root=Path("/tmp/sg")))  # a configured worker starts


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
