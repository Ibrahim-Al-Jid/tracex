"""The bounds every pooled connection carries, read back from the server that applied them.

``make_engine`` is the only place an engine is built, and the statement and idle-in-transaction bounds are the reason it
exists rather than a bare ``create_engine``: a runaway query ends instead of holding a pooled connection until Postgres or
the client gives up. The bounds travel as libpq options on the connection, so the only way to see them is to ask the
server what it set, which is what these do.

A regression here does not fail any other test: the engine still connects, the queries still answer, and the first sign
of it is a query that outlives its bound in production.
"""

from __future__ import annotations

from sqlalchemy import text

from tracex.infrastructure.database.session import (
    DEFAULT_IDLE_IN_TRANSACTION_TIMEOUT_MS,
    DEFAULT_STATEMENT_TIMEOUT_MS,
    make_engine,
)


def _setting(engine, name: str) -> str:
    """The setting in milliseconds, as the server reports it, rather than the shorthand SHOW prints it in."""
    with engine.connect() as conn:
        return str(conn.execute(text("SELECT setting FROM pg_settings WHERE name = :name"), {"name": name}).scalar_one())


def test_every_connection_from_the_engine_carries_the_statement_bound(fresh_db_url) -> None:
    """The default bound is on the connection the server hands out, not only in the call that built the engine."""
    engine = make_engine(fresh_db_url)
    try:
        assert _setting(engine, "statement_timeout") == str(DEFAULT_STATEMENT_TIMEOUT_MS)
        assert _setting(engine, "idle_in_transaction_session_timeout") == str(DEFAULT_IDLE_IN_TRANSACTION_TIMEOUT_MS)
        # Two connections, because the option is applied per connection and the pool may hand out either one.
        with engine.connect() as first, engine.connect() as second:
            for conn in (first, second):
                assert str(conn.execute(text(
                    "SELECT setting FROM pg_settings WHERE name = 'statement_timeout'")).scalar_one()) == \
                    str(DEFAULT_STATEMENT_TIMEOUT_MS)
    finally:
        engine.dispose()


def test_the_engine_takes_the_bound_a_process_configures(fresh_db_url) -> None:
    """A process that sets its own bounds gets them, which is what the settings are for."""
    engine = make_engine(fresh_db_url, statement_timeout_ms=3_000, idle_in_transaction_timeout_ms=4_000)
    try:
        assert _setting(engine, "statement_timeout") == "3000"
        assert _setting(engine, "idle_in_transaction_session_timeout") == "4000"
    finally:
        engine.dispose()
