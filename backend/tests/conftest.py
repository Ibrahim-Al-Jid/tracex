"""Shared fixtures. A real PostgreSQL is required (embedded via pgserver locally; a service in CI).""" 

from __future__ import annotations

import os
import tempfile
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url

BACKEND = Path(__file__).resolve().parents[1]

# The application defaults to production. The suite builds its settings in development (the dev-only reset delivery,
# no SMTP relay needed) unless a test says otherwise; test_settings_environment.py checks the real default.
os.environ.setdefault("TRACEX_ENVIRONMENT", "development")


def alembic_config(url: str) -> Config:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


@pytest.fixture(scope="session")
def pg_admin_url() -> Iterator[str]:
    """SQLAlchemy URL of an admin database. TRACEX_TEST_DATABASE_URL wins (CI service container)."""
    external = os.environ.get("TRACEX_TEST_DATABASE_URL")
    if external:
        yield external
        return
    import pgserver

    tmp = tempfile.mkdtemp(prefix="tracex-pg-")
    server = pgserver.get_server(Path(tmp), cleanup_mode="stop")
    uri = server.get_uri()
    yield uri.replace("postgresql://", "postgresql+psycopg://", 1)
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
