"""Append-only audit trail. No secrets or raw code: only ids, event type, decision and request id."""

from __future__ import annotations

import uuid
from contextvars import ContextVar, Token

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tracex.core.errors import Unavailable
from tracex.infrastructure.observability.logging import request_id_var

#: PostgreSQL's words for an insert that found no partition for its row. It is a property of the deployment, not of the
#: request: the month's partition was never created, or the maintenance pass stopped creating them.
NO_PARTITION = "no partition of relation"


def record(
    conn: Connection, *, event_type: str, outcome: str, actor_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None, target_id: str | None = None, policy_version: str | None = None,
) -> None:
    try:
        conn.execute(
            text(
                "INSERT INTO audit_events(project_id, actor_id, event_type, target_id, request_id, outcome, policy_version) "
                "VALUES (:p, :a, :e, :t, :r, :o, :v)"
            ),
            {"p": project_id, "a": actor_id, "e": event_type, "t": target_id, "r": request_id_var.get(),
             "o": outcome, "v": policy_version},
        )
    except DBAPIError as exc:
        # The request is refused, and the caller is told which service condition refused it instead of receiving a
        # database error. The transaction is already unusable, so this propagates: the request's own transaction rolls
        # back and the envelope answers 503 with `retryable`, which is true once the pass has run.
        if NO_PARTITION in str(exc.orig):
            raise Unavailable("The audit log for this month has no partition; the maintenance pass creates it.") from exc
        raise


class DeferredDenials:
    """Denials collected while a request holds its connection, written once that connection is back in the pool.

    A denial used to be written on a second pooled connection while the request still held its own, so a pool of N
    answered N-1 concurrent denials and the next one waited for a connection only the request holding it could release:
    a burst of denials could exhaust the pool and turn a refusal into a service error. Collecting the rows and writing
    them after the request's connection is released keeps the durability (the rows commit before the answer is sent)
    without ever needing two connections at once.
    """

    def __init__(self) -> None:
        self._rows: list[tuple[str, uuid.UUID | None, str | None]] = []

    def __bool__(self) -> bool:
        return bool(self._rows)

    def add(self, event_type: str, actor_id: uuid.UUID | None, target_id: str | None) -> None:
        self._rows.append((event_type, actor_id, target_id))

    def write(self, engine: Engine) -> None:
        """Write every collected row in one transaction. Raises if the database refuses, and the caller decides."""
        rows, self._rows = self._rows, []
        with engine.begin() as c:
            for event_type, actor_id, target_id in rows:
                record(c, event_type=event_type, outcome="denied", actor_id=actor_id, target_id=target_id)


#: The collector for the request in flight, when one is collecting. Outside a request nothing is set, and a denial is
#: written where it happens.
_collector: ContextVar[DeferredDenials | None] = ContextVar("tracex_denied_events", default=None)


def begin_collection() -> Token[DeferredDenials | None]:
    return _collector.set(DeferredDenials())


def end_collection(token: Token[DeferredDenials | None]) -> DeferredDenials | None:
    collector = _collector.get()
    _collector.reset(token)
    return collector


def defer(event_type: str, *, actor_id: uuid.UUID | None, target_id: str | None) -> bool:
    """Collect one denial for the request to write later. False when no request is collecting, so the caller writes it."""
    collector = _collector.get()
    if collector is None:
        return False
    collector.add(event_type, actor_id, target_id)
    return True
