"""Engine creation and transaction boundary. Services receive a ``Connection`` inside a transaction."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Connection, Engine, create_engine

#: The connection budget of one process, stated once because every entrypoint uses it. Five connections are held and
#: ten more are allowed, so a process can reach fifteen; a request that cannot get one waits ``POOL_TIMEOUT_SECONDS``
#: and is then refused with a retryable 503 (``api/app.py`` maps the pool's timeout). The arithmetic against Postgres's
#: connection limit, and the alternative for when the process count grows, are in ``docs/foundation/scale-budget.md``.
POOL_SIZE = 5
MAX_OVERFLOW = 10
POOL_TIMEOUT_SECONDS = 5.0


def make_engine(url: str) -> Engine:
    """The engine the API, the worker and the purge all build.

    ``pool_pre_ping`` survives a database restart. The pool is bounded on purpose: waiting for a connection is a
    service condition, not a bug, so it has to end quickly and answer something a client can retry.
    """
    return create_engine(
        url, future=True, pool_pre_ping=True,
        pool_size=POOL_SIZE, max_overflow=MAX_OVERFLOW, pool_timeout=POOL_TIMEOUT_SECONDS,
    )


@contextmanager
def transaction(engine: Engine) -> Iterator[Connection]:
    """One transaction per unit of work; commit on success, roll back on any exception."""
    with engine.begin() as conn:
        yield conn
