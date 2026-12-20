"""Owner override of one finding's priority (risk-policy-3).

Append-only history in `finding_overrides`: the newest row for a finding is the one in force, and a row with no priority
removes the override. An override is applied to the risk assessment of later runs (the pipeline reads it when it
assesses an occurrence); it never edits an assessment that is already stored. Who may call `set_override` is decided by
the caller (the API checks the project owner); this module records the change and an audit entry.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection

from tracex.deterministic.adjudicate.risk import OVERRIDE_PRIORITIES, Override
from tracex.security import audit


class OverrideError(ValueError):
    """The request cannot be recorded as it stands: a priority outside the vocabulary, or a reason of the wrong length."""


class OverrideNotFound(OverrideError):
    """The finding is not in this project.

    Its own type because the answer to it is a 404 and not a 422, and a route that has to tell the two apart by reading
    the exception's English turns a reworded message into a wrong status code (ERR-11). The message stays, because a log
    line and a caller's own handling may still want to read it.
    """


def current(conn: Connection, project_id: Any, finding_id: Any) -> Override | None:
    row = conn.execute(
        text("SELECT priority, reason FROM finding_overrides WHERE project_id=:p AND finding_id=:f "
             "ORDER BY created_at DESC, id DESC LIMIT 1"), {"p": project_id, "f": finding_id}).first()
    return Override(row.priority, row.reason) if row is not None and row.priority is not None else None


def set_override(conn: Connection, project_id: Any, finding_id: Any, priority: str | None, reason: str, actor_id: UUID) -> None:
    """priority None removes the override. The finding must belong to the project (the composite key enforces it)."""
    if priority is not None and priority not in OVERRIDE_PRIORITIES:
        raise OverrideError(f"priority must be one of {', '.join(OVERRIDE_PRIORITIES)}")
    reason = (reason or "").strip()
    if not 3 <= len(reason) <= 500:
        raise OverrideError("a reason of 3 to 500 characters is required")
    if conn.execute(text("SELECT 1 FROM findings WHERE project_id=:p AND id=:f"), {"p": project_id, "f": finding_id}).first() is None:
        raise OverrideNotFound("finding not found in this project")
    conn.execute(text("INSERT INTO finding_overrides(project_id,finding_id,priority,reason,actor_id) VALUES (:p,:f,:pr,:r,:a)"),
                 {"p": project_id, "f": finding_id, "pr": priority, "r": reason, "a": actor_id})
    audit.record(conn, event_type="finding.override" if priority else "finding.override_removed", outcome="allowed",
                 actor_id=actor_id, project_id=project_id, target_id=str(finding_id), policy_version="risk-policy-3")
