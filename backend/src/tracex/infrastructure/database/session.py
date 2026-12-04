"""Engine creation and transaction boundary. Services receive a ``Connection`` inside a transaction."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Connection, Engine, create_engine, text

#: The connection budget of one process, stated once because every entrypoint uses it. Five connections are held and
#: ten more are allowed, so a process can reach fifteen; a request that cannot get one waits ``POOL_TIMEOUT_SECONDS``
#: and is then refused with a retryable 503 (``api/app.py`` maps the pool's timeout). The arithmetic against Postgres's
#: connection limit, and the alternative for when the process count grows, are in ``docs/foundation/scale-budget.md``.
POOL_SIZE = 5
MAX_OVERFLOW = 10
POOL_TIMEOUT_SECONDS = 5.0

#: Every connection carries a statement bound, so a runaway query ends instead of holding a pooled connection until
#: Postgres or the client gives up. The defaults are ``Settings.statement_timeout_ms`` and
#: ``Settings.idle_in_transaction_timeout_ms``; a process passes its own values into ``make_engine``.
DEFAULT_STATEMENT_TIMEOUT_MS = 15_000
DEFAULT_IDLE_IN_TRANSACTION_TIMEOUT_MS = 30_000

#: The one transaction that legitimately runs long: publication inserts one statement per finding, and a 15-second
#: bound would cut a large run in the middle of it. ``_publish`` widens its own bound to this and nothing else does.
PUBLISH_STATEMENT_TIMEOUT_MS = 300_000

#: Postgres's SQLSTATE for a cancelled statement (``query_canceled``), which is what a statement timeout raises.
QUERY_CANCELED = "57014"


def statement_timeout_options(statement_timeout_ms: int, idle_in_transaction_timeout_ms: int) -> dict[str, str]:
    """The libpq ``options`` that apply both bounds to every connection the engine opens."""
    return {
        "options": (
            f"-c statement_timeout={int(statement_timeout_ms)} "
            f"-c idle_in_transaction_session_timeout={int(idle_in_transaction_timeout_ms)}"
        )
    }


def is_statement_timeout(exc: BaseException) -> bool:
    """True when this is a statement cancelled by a timeout, rather than a broken query or a broken connection.

    The distinction matters at the edge: a cancelled statement is a service condition a client can retry, and it must
    not read as "something went wrong" (500). Both the SQLAlchemy wrapper and the driver error underneath it are
    checked, because either can be what reaches the caller.
    """
    for candidate in (exc, getattr(exc, "orig", None)):
        if candidate is not None and getattr(candidate, "sqlstate", None) == QUERY_CANCELED:
            return True
        if candidate is not None and getattr(candidate, "pgcode", None) == QUERY_CANCELED:
            return True
    return False


def widen_statement_timeout(conn: Connection, milliseconds: int) -> None:
    """Give the current transaction its own statement bound.

    ``set_config(..., true)`` is transaction-local, so the wider bound ends with the transaction and no other
    statement on that pooled connection inherits it.
    """
    conn.execute(text("SELECT set_config('statement_timeout', :value, true)"), {"value": f"{int(milliseconds)}ms"})


def make_engine(
    url: str,
    *,
    statement_timeout_ms: int = DEFAULT_STATEMENT_TIMEOUT_MS,
    idle_in_transaction_timeout_ms: int = DEFAULT_IDLE_IN_TRANSACTION_TIMEOUT_MS,
) -> Engine:
    """The engine the API, the worker and the purge all build.

    ``pool_pre_ping`` survives a database restart. The pool is bounded on purpose: waiting for a connection is a
    service condition, not a bug, so it has to end quickly and answer something a client can retry. Every connection
    also carries a statement bound and an idle-in-transaction bound (ADR-035), so one slow query cannot hold a
    pooled connection indefinitely.
    """
    return create_engine(
        url, future=True, pool_pre_ping=True,
        pool_size=POOL_SIZE, max_overflow=MAX_OVERFLOW, pool_timeout=POOL_TIMEOUT_SECONDS,
        connect_args=statement_timeout_options(statement_timeout_ms, idle_in_transaction_timeout_ms),
    )


@contextmanager
def transaction(engine: Engine) -> Iterator[Connection]:
    """One transaction per unit of work; commit on success, roll back on any exception."""
    with engine.begin() as conn:
        yield conn
