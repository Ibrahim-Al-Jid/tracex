"""Every connection carries a statement bound, and a cancelled statement answers a retryable 503 (ADR-035).

What is pinned here: the default bounds are on the engine every entrypoint builds, a statement past its bound is
cancelled and is recognised as a timeout rather than a broken query, the widening the publish transaction does is
transaction-local and ends with that transaction, and a request whose query hits the bound answers 503 `unavailable`
with `retryable: true` instead of 500.
"""
from __future__ import annotations

import pytest
from alembic import command
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from tests.conftest import alembic_config
from tests.test_api_flow import NOW, ORIGIN, SECRET, KeyedClient, csrf_for, hash_token

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.infrastructure.database.session import (
    PUBLISH_STATEMENT_TIMEOUT_MS,
    is_statement_timeout,
    make_engine,
    statement_timeout_options,
    widen_statement_timeout,
)
from tracex.infrastructure.storage.objects import LocalObjectStore
from tracex.modules.identity import sessions
from tracex.security.session_policy import COOKIE_NAME


def test_every_connection_carries_the_default_bounds(fresh_db_url) -> None:
    engine = make_engine(fresh_db_url)
    try:
        with engine.connect() as conn:
            assert conn.execute(text("SHOW statement_timeout")).scalar_one() == "15s"
            assert conn.execute(text("SHOW idle_in_transaction_session_timeout")).scalar_one() == "30s"
    finally:
        engine.dispose()


def test_the_bounds_come_from_the_settings(fresh_db_url) -> None:
    settings = Settings(session_secret=SecretStr(SECRET), statement_timeout_ms=2500, idle_in_transaction_timeout_ms=4000)
    engine = make_engine(
        fresh_db_url,
        statement_timeout_ms=settings.statement_timeout_ms,
        idle_in_transaction_timeout_ms=settings.idle_in_transaction_timeout_ms,
    )
    try:
        with engine.connect() as conn:
            assert conn.execute(text("SHOW statement_timeout")).scalar_one() == "2500ms"
            assert conn.execute(text("SHOW idle_in_transaction_session_timeout")).scalar_one() == "4s"
    finally:
        engine.dispose()


def test_a_statement_past_its_bound_is_cancelled_and_reads_as_a_timeout(fresh_db_url) -> None:
    engine = make_engine(fresh_db_url, statement_timeout_ms=50)
    try:
        with pytest.raises(DBAPIError) as caught, engine.connect() as conn:
            conn.execute(text("SELECT pg_sleep(0.5)"))
        assert is_statement_timeout(caught.value)
        assert "statement timeout" in str(caught.value).lower()
    finally:
        engine.dispose()


def test_another_failure_is_not_mistaken_for_a_timeout() -> None:
    assert not is_statement_timeout(ValueError("boom"))

    class MissingTable:
        pgcode = "42P01"
        sqlstate = "42P01"

    assert not is_statement_timeout(MissingTable())


def test_widening_ends_with_the_transaction_it_widened(fresh_db_url) -> None:
    engine = make_engine(fresh_db_url, statement_timeout_ms=50)
    try:
        with engine.begin() as conn:
            assert conn.execute(text("SHOW statement_timeout")).scalar_one() == "50ms"
            widen_statement_timeout(conn, PUBLISH_STATEMENT_TIMEOUT_MS)
            assert conn.execute(text("SHOW statement_timeout")).scalar_one() == "5min"
        # The wider bound was transaction-local: the next transaction on the same pooled connection is back at 50 ms.
        with engine.begin() as conn:
            assert conn.execute(text("SHOW statement_timeout")).scalar_one() == "50ms"
    finally:
        engine.dispose()


def test_the_options_apply_both_bounds() -> None:
    options = statement_timeout_options(15000, 30000)["options"]
    assert "-c statement_timeout=15000" in options
    assert "-c idle_in_transaction_session_timeout=30000" in options


def test_a_timed_out_request_answers_a_retryable_503(fresh_db_url, tmp_path) -> None:
    """A query that hits its bound is a service condition, not a bug: the client is told to retry, not that it failed."""
    command.upgrade(alembic_config(fresh_db_url), "head")
    setup = create_engine(fresh_db_url)
    with setup.begin() as conn:
        account = conn.execute(text("INSERT INTO accounts(email) VALUES ('a@x.test') RETURNING id")).scalar_one()
        token = sessions.create_session(conn, account, NOW, 3600)
    setup.dispose()

    engine = make_engine(fresh_db_url, statement_timeout_ms=200)
    app = create_app(engine, Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                                      secret_store_dir=tmp_path / "sec"), load_limits(), clock=lambda: NOW,
                     store=LocalObjectStore(tmp_path / "obj"))
    client = KeyedClient(app, base_url=ORIGIN)
    client.cookies.set(COOKIE_NAME, token)

    holder = create_engine(fresh_db_url)
    try:
        # Another session holds the projects table, so the list query waits until its 200 ms bound cancels it.
        with holder.begin() as blocked:
            blocked.execute(text("LOCK TABLE projects IN ACCESS EXCLUSIVE MODE"))
            response = client.get("/v1/projects")
    finally:
        holder.dispose()
        engine.dispose()

    assert response.status_code == 503
    body = response.json()
    assert body["code"] == "unavailable"
    assert body["retryable"] is True


def test_the_rest_of_the_request_contract_still_answers_normally(fresh_db_url, tmp_path) -> None:
    """The bound must not change an ordinary request: a list with no lock held answers 200."""
    command.upgrade(alembic_config(fresh_db_url), "head")
    setup = create_engine(fresh_db_url)
    with setup.begin() as conn:
        account = conn.execute(text("INSERT INTO accounts(email) VALUES ('b@x.test') RETURNING id")).scalar_one()
        token = sessions.create_session(conn, account, NOW, 3600)
    setup.dispose()
    engine = make_engine(fresh_db_url, statement_timeout_ms=200)
    app = create_app(engine, Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                                      secret_store_dir=tmp_path / "sec"), load_limits(), clock=lambda: NOW,
                     store=LocalObjectStore(tmp_path / "obj"))
    client = KeyedClient(app, base_url=ORIGIN)
    client.cookies.set(COOKIE_NAME, token)
    headers = {"Origin": ORIGIN, "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(token))}
    try:
        assert client.get("/v1/projects").status_code == 200
        assert client.post("/v1/projects", json={"name": "still works"}, headers=headers).status_code == 201
    finally:
        engine.dispose()


def test_the_maintenance_pass_builds_its_engine_from_the_settings(fresh_db_url) -> None:
    """The pass builds its own engine, so it has to pass the bounds: with the defaults alone an operator's
    TRACEX_STATEMENT_TIMEOUT_MS would apply to the API, the worker and the purge but not to this entrypoint."""
    from tracex.worker.maintenance import build_engine

    settings = Settings(session_secret=SecretStr(SECRET), database_url=fresh_db_url,
                        statement_timeout_ms=1234, idle_in_transaction_timeout_ms=5678)
    engine = build_engine(settings)
    try:
        with engine.connect() as conn:
            assert conn.execute(text("SHOW statement_timeout")).scalar_one() == "1234ms"
            assert conn.execute(text("SHOW idle_in_transaction_session_timeout")).scalar_one() == "5678ms"
    finally:
        engine.dispose()
