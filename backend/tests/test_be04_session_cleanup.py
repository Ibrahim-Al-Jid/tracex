"""The session's embedded Postgres is gone when the session ends.

The guard itself is the session finalizer in `conftest.py`: it fails the session if a postgres process serving the
session's pgdata directory is still running after the server fixture finished. A guard that can never fire is worth
nothing, so these two tests pin the detector: it finds the server while the session is live, and it ignores a
directory no server is using.
"""
from __future__ import annotations

from pathlib import Path

import conftest


def test_the_detector_finds_the_running_server(pg_admin_url: str) -> None:
    assert pg_admin_url.startswith("postgresql+psycopg://")
    pgdata = conftest._PG_STATE.get("pgdata")
    assert pgdata, "the session started no embedded server, so the cleanup guard has nothing to check"
    assert conftest.postgres_processes(Path(pgdata)), "the detector cannot see a server that is running"


def test_the_detector_ignores_a_directory_no_server_uses(tmp_path: Path) -> None:
    assert conftest.postgres_processes(tmp_path) == []
