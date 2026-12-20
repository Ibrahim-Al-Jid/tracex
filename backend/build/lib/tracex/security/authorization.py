"""Authorization is enforced in code on every operation (SEC-001). Foreign and missing objects are
indistinguishable (same 404 shape); there is no enumeration of other accounts' resources."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, text

from tracex.core.errors import NotFound
from tracex.core.ids import parse_id


@dataclass(frozen=True)
class Principal:
    account_id: uuid.UUID
    session_id: uuid.UUID
    token_hash: str


def require_project(conn: Connection, principal: Principal, project_id: str) -> Any:
    """The caller's own active project, or ``NotFound``: a foreign project and a missing one answer the same.

    A refusal is not recorded here. The row would be written in the request's transaction, and the ``NotFound`` that
    follows rolls that transaction back, so the record of the refusal would be lost with it. The caller records it
    through the writer that runs after the response and commits on its own (``api/deps.py``), which is why this function
    has no switch to write one (IMP-37).
    """
    pid = parse_id(project_id)
    row = None
    if pid is not None:
        row = conn.execute(
            text("SELECT id, account_id, name, state, retention_policy, created_at, updated_at FROM projects "
                 "WHERE id=:p AND account_id=:a AND state='active'"),
            {"p": pid, "a": principal.account_id},
        ).first()
    if row is None:
        raise NotFound()
    return row
