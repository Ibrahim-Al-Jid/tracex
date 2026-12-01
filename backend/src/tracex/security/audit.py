"""Append-only audit trail. No secrets or raw code: only ids, event type, decision and request id."""

from __future__ import annotations

import uuid

from sqlalchemy import Connection, text

from tracex.infrastructure.observability.logging import request_id_var


def record(
    conn: Connection, *, event_type: str, outcome: str, actor_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None, target_id: str | None = None, policy_version: str | None = None,
) -> None:
    conn.execute(
        text(
            "INSERT INTO audit_events(project_id, actor_id, event_type, target_id, request_id, outcome, policy_version) "
            "VALUES (:p, :a, :e, :t, :r, :o, :v)"
        ),
        {"p": project_id, "a": actor_id, "e": event_type, "t": target_id, "r": request_id_var.get(), "o": outcome,
         "v": policy_version},
    )
