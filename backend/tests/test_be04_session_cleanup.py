"""The session's embedded Postgres is gone when the session ends.

The guard itself is the session finalizer in `conftest.py`: it fails the session if a postgres process serving the
session's pgdata directory is still running after the server fixture finished. A guard that can never fire is worth
nothing, so these tests pin it, and they have to hold wherever the suite runs.

CI points the suite at a service container (`TRACEX_TEST_DATABASE_URL`), so no embedded server is started there and
`conftest._PG_STATE` stays empty: the guard has nothing to check, and a test that asserted a running embedded server
failed the run by asserting something the session never started. What is proved below does not depend on which
database the session uses. The detector is shown a process it must see and then must lose, the finalizer is shown a
surviving server and must fail the session, and the finalizer is shown a clean session and must let it end. When the
session did start an embedded server, the real server is checked as well.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import conftest


def _server_like_process(pgdata: Path) -> subprocess.Popen[bytes]:
    """A process whose command line has the shape the detector looks for: a server serving ``pgdata``."""
    return subprocess.Popen(  # noqa: S603 - the interpreter running this test, with fixed arguments
        [sys.executable, "-c", "import time; time.sleep(60)", "postgres", str(pgdata)])


def _visible(pgdata: Path, pid: int, seconds: float = 10.0) -> list[int]:
    """The detector's answer, polled until it has seen ``pid`` or the wait is over."""
    deadline = time.monotonic() + seconds
    found = conftest.postgres_processes(pgdata)
    while time.monotonic() < deadline and pid not in found:
        time.sleep(0.05)
        found = conftest.postgres_processes(pgdata)
    return found


def _finalizer():
    """The session finalizer's generator, entered the way the session enters it."""
    fixture = conftest._postgres_cleanup_guard
    return getattr(fixture, "__wrapped__", fixture)()


def test_the_detector_finds_a_running_server_and_loses_it_when_it_stops(tmp_path: Path) -> None:
    child = _server_like_process(tmp_path)
    try:
        assert child.pid in _visible(tmp_path, child.pid), "the detector cannot see a process that is running"
    finally:
        child.kill()
        child.wait()
    assert conftest.postgres_processes(tmp_path) == [], "the detector still reports a process that has exited"


def test_the_guard_fails_a_session_that_leaves_a_server_running(tmp_path: Path,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    child = _server_like_process(tmp_path)
    try:
        assert child.pid in _visible(tmp_path, child.pid)
        monkeypatch.setitem(conftest._PG_STATE, "pgdata", str(tmp_path))
        guard = _finalizer()
        next(guard)  # the session's tests run here
        with pytest.raises(AssertionError, match="still running"):
            next(guard)  # the session ends with the server still up, so the guard has to fail it
    finally:
        child.kill()
        child.wait()


def test_the_guard_passes_a_session_that_left_nothing_running(tmp_path: Path,
                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(conftest._PG_STATE, "pgdata", str(tmp_path))
    guard = _finalizer()
    next(guard)  # the session's tests run here
    with pytest.raises(StopIteration):  # the finalizer is satisfied and the session ends quietly
        next(guard)


def test_the_detector_finds_the_session_server_when_one_was_started(pg_admin_url: str) -> None:
    pgdata = conftest._PG_STATE.get("pgdata")
    if pgdata is None:
        # An external database (the CI service container): nothing embedded to find. The guard is proved above.
        assert pg_admin_url == os.environ["TRACEX_TEST_DATABASE_URL"]
        return
    assert conftest.postgres_processes(Path(pgdata)), "the detector cannot see the embedded server that is running"


def test_the_detector_ignores_a_directory_no_server_uses(tmp_path: Path) -> None:
    assert conftest.postgres_processes(tmp_path) == []
