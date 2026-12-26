"""Shared fixtures. A real PostgreSQL is required (embedded via pgserver locally; a service in CI).""" 

from __future__ import annotations

import os
import tempfile
import threading
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from tests.tool_requirements import DEFAULT_TOOL_ROOT

from tracex.core.limits import load_limits
from tracex.deterministic.catalog import load_registry
from tracex.engine.run import Attempt

# The engine reaches the agent side through tracex.seam and names no agent module, so the side an attempt uses
# when it carries none is installed once, here, for the whole suite.
import tracex.bootstrap.agent_side  # noqa: E402,F401 - installed for its side effect

BACKEND = Path(__file__).resolve().parents[1]

# The application defaults to production. The suite builds its settings in development (the dev-only reset delivery,
# no SMTP relay needed) unless a test says otherwise; test_settings_environment.py checks the real default.
os.environ.setdefault("TRACEX_ENVIRONMENT", "development")

#: The clock every end-to-end test runs on, and the directory the sandbox tools are installed under. Both live here now
#: because the run setup below needs them; test_pipeline_e2e re-exports them for the files that already import them there.
#: The tool root follows `TRACEX_ANALYZER_TOOL_ROOT`, the same variable the application reads, so a developer whose
#: analyzers live elsewhere gets real runs rather than silent skips from some files and real runs from others.
NOW = datetime(2026, 1, 1, tzinfo=UTC)
TOOL_ROOT = Path(os.environ.get("TRACEX_ANALYZER_TOOL_ROOT", str(DEFAULT_TOOL_ROOT)))


def run_attempt(engine, job, store, **extra):
    """One attempt over a claimed job, built the way every end-to-end test builds it.

    Twenty-four tests wrote this call out by hand, seven keyword arguments each, so a change to the run's inputs meant
    twenty-four edits and the copies drifted. The registry and the limits are the real ones, the clock is fixed and the
    tool root is the installed sandbox; a test that needs a different value passes it and keeps its own call.
    """
    return Attempt(engine=engine, job=job, store=store, reg=load_registry(), limits=load_limits(),
                   tool_root=TOOL_ROOT, now=NOW, **extra)


def alembic_config(url: str) -> Config:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


#: The pgdata directory of the embedded server this session started, so the cleanup guard can look for it.
_PG_STATE: dict[str, str] = {}


def postgres_processes(pgdata: Path) -> list[int]:
    """PIDs of live postgres processes serving this pgdata directory.

    A server started by ``pg_ctl`` is not a child of this process, so the check looks at each process's command line
    for the pgdata path instead of at parentage. It returns [] once the server is stopped, which is the condition the
    guard and the fixture below assert.
    """
    marker = str(pgdata)
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            cmdline = (entry / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
        except OSError:
            continue
        if "postgres" in cmdline and marker in cmdline:
            found.append(int(entry.name))
    return found


@pytest.fixture(scope="session")
def _postgres_cleanup_guard() -> Iterator[None]:
    """Runs last: the server the session started must be gone by the time the interpreter shuts down."""
    yield
    pgdata = _PG_STATE.get("pgdata")
    if pgdata is None:
        return
    left = postgres_processes(Path(pgdata))
    assert left == [], f"postgres still running after the session fixture finished: {left}"


@pytest.fixture(scope="session")
def pg_admin_url(_postgres_cleanup_guard: None) -> Iterator[str]:
    """SQLAlchemy URL of an admin database. TRACEX_TEST_DATABASE_URL wins (CI service container)."""
    external = os.environ.get("TRACEX_TEST_DATABASE_URL")
    if external:
        yield external
        return
    import pgserver

    tmp = tempfile.mkdtemp(prefix="tracex-pg-")
    server = pgserver.get_server(Path(tmp), cleanup_mode="delete")
    _PG_STATE["pgdata"] = str(server.pgdata)
    uri = server.get_uri()
    try:
        yield uri.replace("postgresql://", "postgresql+psycopg://", 1)
    finally:
        # Stop the server while the log stream is still open. "delete" mode is what unregisters pgserver's own
        # shutdown hook and removes the temporary pgdata; in "stop" mode the hook runs again at interpreter exit and
        # logs to a closed stream, which raises during shutdown and swallows the test session's summary line.
        server.cleanup()


def _swap_db(url: str, name: str) -> str:
    return make_url(url).set(database=name).render_as_string(hide_password=False)


@pytest.fixture()
def fresh_db_url(pg_admin_url: str) -> Iterator[str]:
    """An empty, uniquely named database per test."""
    name = "tx_" + uuid.uuid4().hex[:12]
    admin = create_engine(pg_admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = _swap_db(pg_admin_url, name)
    try:
        yield url
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture()
def migrated_url(fresh_db_url: str) -> str:
    command.upgrade(alembic_config(fresh_db_url), "head")
    return fresh_db_url


@pytest.fixture()
def engine(migrated_url: str) -> Iterator[Engine]:
    eng = create_engine(migrated_url, future=True)
    try:
        yield eng
    finally:
        eng.dispose()


#: The threads this codebase starts itself, by the name it gives them. A thread on this list has an owner inside the
#: test or the call the test made, so it has to be gone when the test ends. A leaked one keeps reading a database the
#: test's teardown has already dropped: one shard carried 155 of them, each opening a connection a second to a database
#: that no longer existed, and the flood starved the server a real query was using until that query hit its timeout.
_OUR_THREADS = ("run-stop-watcher", "lease-heartbeat")
_OUR_THREAD_PREFIXES = ("tx-tool",)


def _our_threads_alive() -> list[str]:
    return [t.name for t in threading.enumerate()
            if t.name in _OUR_THREADS or t.name.startswith(_OUR_THREAD_PREFIXES)]


@pytest.fixture(autouse=True)
def _no_thread_of_ours_outlives_its_test(request: pytest.FixtureRequest) -> Iterator[None]:
    """Whoever starts one of our threads stops it before the test that started it ends.

    The guard is here rather than in one test because the failure is never in the test that leaks: it is in a later
    test on the same shard, as a query that times out on a server nobody meant to be hammering.
    """
    yield
    deadline = time.monotonic() + 2.0
    left = _our_threads_alive()
    while left and time.monotonic() < deadline:
        time.sleep(0.02)
        left = _our_threads_alive()
    assert left == [], f"{request.node.nodeid} left {len(left)} thread(s) running: {left}"


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """CI splits the suite across machines: TRACEX_TEST_SHARD="i/n" keeps every n-th test of the sorted test ids.

    The split is by test, deterministic and disjoint, so n shards together run exactly the tests one run would
    (the CI aggregate job checks that against a full collection). TRACEX_TEST_SHARD_IDS names a file that receives
    the ids this shard selected. Unset, nothing changes and every test runs.
    """
    spec = os.environ.get("TRACEX_TEST_SHARD")
    if not spec:
        return
    try:
        index_text, count_text = spec.split("/")
        index, count = int(index_text), int(count_text)
    except ValueError:
        raise pytest.UsageError(f"TRACEX_TEST_SHARD must look like 2/4, got {spec!r}") from None
    if not 1 <= index <= count:
        raise pytest.UsageError(f"TRACEX_TEST_SHARD index out of range: {spec!r}")
    ordered = sorted(item.nodeid for item in items)
    if len(set(ordered)) != len(ordered):
        raise pytest.UsageError("duplicate test ids, so the suite cannot be split safely")
    keep = {nodeid for position, nodeid in enumerate(ordered) if position % count == index - 1}
    selected = [item for item in items if item.nodeid in keep]
    dropped = [item for item in items if item.nodeid not in keep]
    config.hook.pytest_deselected(items=dropped)
    items[:] = selected
    ids_file = os.environ.get("TRACEX_TEST_SHARD_IDS")
    if ids_file:
        Path(ids_file).write_text("".join(item.nodeid + "\n" for item in selected), encoding="utf-8")
