"""Engine creation and transaction boundary. Services receive a ``Connection`` inside a transaction."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Connection, Engine, create_engine


def make_engine(url: str) -> Engine:
    # pool_pre_ping survives restarts; statement timeout bounds runaway queries (fail closed).
    return create_engine(
        url, future=True, pool_pre_ping=True, pool_size=5, max_overflow=5,
        connect_args={"options": "-c statement_timeout=15000 -c idle_in_transaction_session_timeout=30000"},
    )


@contextmanager
def transaction(engine: Engine) -> Iterator[Connection]:
    """One transaction per unit of work; commit on success, roll back on any exception."""
    with engine.begin() as conn:
        yield conn
