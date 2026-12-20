"""What the owner decided about a finding: open, false positive, accepted risk, or fixed.

Append-only history in `finding_dispositions`: the newest row for a finding is the one in force, and every row keeps its
actor, its reason and its time. An accepted risk carries an optional expiry, and one whose expiry has passed reads as
open without anyone writing a row for it: the decision expired, the finding did not change.

A finding marked fixed that a later run observes again is not silently reopened. The run records its own row with
`cause = 'regressed'`, so the report says the finding came back rather than that it was never fixed.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, text

from tracex.security import audit

#: The states an owner may set. `open` is also what an expired accepted risk reads as.
DISPOSITIONS = ("open", "false_positive", "accepted_risk", "fixed")

OWNER_CAUSE = "owner"
REGRESSED_CAUSE = "regressed"
REGRESSED_REASON = "observed again after the owner marked it fixed"


class DispositionError(ValueError):
    """The decision cannot be recorded as it stands: an unknown state, a reason of the wrong length, a bad expiry."""


class DispositionNotFound(DispositionError):
    """The finding is not in this project: a 404, not a rejected decision (ERR-11).

    A subclass rather than a flag so the route maps a type, the way every other refusal in the API is mapped, instead of
    searching the message for "not found".
    """


@dataclass(frozen=True)
class Disposition:
    state: str
    reason: str
    expires_at: datetime | None
    cause: str
    at: datetime


def current(conn: Connection, project_id: Any, finding_id: Any, now: datetime) -> Disposition | None:
    """The decision in force, with an accepted risk past its expiry read as open. None when nobody has decided."""
    row = conn.execute(
        text("SELECT state, reason, expires_at, cause, created_at FROM finding_dispositions "
             "WHERE project_id=:p AND finding_id=:f ORDER BY seq DESC LIMIT 1"),
        {"p": project_id, "f": finding_id}).first()
    if row is None:
        return None
    state = "open" if row.state == "accepted_risk" and row.expires_at is not None and row.expires_at <= now else row.state
    return Disposition(state, row.reason, row.expires_at, row.cause, row.created_at)


def current_for(conn: Connection, project_id: Any, finding_ids: list[Any], now: datetime) -> dict[str, Disposition]:
    """The decision in force for each finding of a page, in one read: the newest row per finding, an expired accepted
    risk read as open. A finding nobody has decided about is absent from the answer."""
    if not finding_ids:
        return {}
    rows = conn.execute(
        text("SELECT DISTINCT ON (finding_id) finding_id, state, reason, expires_at, cause, created_at "
             "FROM finding_dispositions WHERE project_id=:p AND finding_id = ANY(CAST(:ids AS uuid[])) "
             "ORDER BY finding_id, seq DESC"),
        {"p": project_id, "ids": [str(fid) for fid in finding_ids]}).all()
    out: dict[str, Disposition] = {}
    for row in rows:
        state = "open" if row.state == "accepted_risk" and row.expires_at is not None and row.expires_at <= now \
            else row.state
        out[str(row.finding_id)] = Disposition(state, row.reason, row.expires_at, row.cause, row.created_at)
    return out


def state_of(conn: Connection, project_id: Any, finding_id: Any, now: datetime) -> str:
    """The state a reader sees. A finding nobody has decided about is open."""
    decision = current(conn, project_id, finding_id, now)
    return decision.state if decision is not None else "open"


def set_disposition(conn: Connection, project_id: Any, finding_id: Any, *, state: str, reason: str,
                    actor_id: UUID, now: datetime, expires_at: datetime | None = None) -> Disposition:
    """Record the owner's decision. The finding must belong to the project, which the composite key enforces."""
    if state not in DISPOSITIONS:
        raise DispositionError(f"state must be one of {', '.join(DISPOSITIONS)}")
    reason = (reason or "").strip()
    if not 3 <= len(reason) <= 500:
        raise DispositionError("a reason of 3 to 500 characters is required")
    if expires_at is not None:
        if state != "accepted_risk":
            raise DispositionError("only an accepted risk carries an expiry")
        if expires_at <= now:
            raise DispositionError("an expiry in the past would read as open the moment it was written")
    if conn.execute(text("SELECT 1 FROM findings WHERE project_id=:p AND id=:f"),
                    {"p": project_id, "f": finding_id}).first() is None:
        raise DispositionNotFound("finding not found in this project")
    conn.execute(
        text("INSERT INTO finding_dispositions(project_id,finding_id,state,reason,expires_at,actor_id,cause) "
             "VALUES (:p,:f,:s,:r,:e,:a,:c)"),
        {"p": project_id, "f": finding_id, "s": state, "r": reason, "e": expires_at, "a": actor_id,
         "c": OWNER_CAUSE})
    audit.record(conn, event_type="finding.disposition", outcome="allowed", actor_id=actor_id, project_id=project_id,
                 target_id=str(finding_id))
    decision = current(conn, project_id, finding_id, now)
    if decision is None:  # the row was written above, so this is this function's bug and not the caller's input
        raise DispositionError("the disposition was written and could not be read back")
    return decision


def record_regression(conn: Connection, project_id: Any, finding_id: Any, now: datetime) -> bool:
    """A run observed a finding the owner had marked fixed: say so, and only when that is the state in force."""
    if state_of(conn, project_id, finding_id, now) != "fixed":
        return False
    conn.execute(
        text("INSERT INTO finding_dispositions(project_id,finding_id,state,reason,cause) VALUES (:p,:f,'open',:r,:c)"),
        {"p": project_id, "f": finding_id, "r": REGRESSED_REASON, "c": REGRESSED_CAUSE})
    return True
