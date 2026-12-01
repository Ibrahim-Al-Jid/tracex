"""Authorization is enforced in code on every operation (SEC-001). Foreign and missing objects are
indistinguishable (same 404 shape); there is no enumeration of other accounts' resources."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, text

from tracex.core.errors import NotFound
from tracex.core.ids import parse_id
from tracex.security import audit


@dataclass(frozen=True)
class Principal:
    account_id: uuid.UUID
    session_id: uuid.UUID
    token_hash: str


def require_project(conn: Connection, principal: Principal, project_id: str, *, audit_denial: bool = True) -> Any:
    pid = parse_id(project_id)
    row = None
    if pid is not None:
        row = conn.execute(
            text("SELECT id, account_id, name, state, retention_policy, created_at, updated_at FROM projects "
                 "WHERE id=:p AND account_id=:a AND state='active'"),
            {"p": pid, "a": principal.account_id},
        ).first()
    if row is None:
        if audit_denial:
            audit.record(conn, event_type="project.access", outcome="denied", actor_id=principal.account_id,
                         target_id=project_id[:64])
        raise NotFound()
    return row


def require_account_owned(conn: Connection, principal: Principal, table: str, object_id: str) -> Any:
    if table not in {"model_connections", "github_connections"}:
        raise ValueError("table is not account-scoped")
    oid = parse_id(object_id)
    row = None
    if oid is not None:
        row = conn.execute(
            text(f"SELECT * FROM {table} WHERE id=:i AND account_id=:a"), {"i": oid, "a": principal.account_id}  # noqa: S608
        ).first()
    if row is None:
        raise NotFound()
    return row
