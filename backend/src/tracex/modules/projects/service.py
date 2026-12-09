"""The project domain: creating one, listing and reading them, renaming, deleting and restoring.

The route module above this one owns HTTP: it resolves the principal, reads the query parameters, plays back an
idempotent retry and turns these values into response models. What a project is, what a delete does to the work queued
under it, and what a restore may bring back live here, so the worker, the purge job and a test all read the same rules.

Every function here writes inside the caller's transaction. Nothing opens one of its own and nothing commits: a delete
that committed after revoking access but before stopping the queued work would leave a project nobody can see with a
job still running, which is the failure this ordering exists to prevent.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, text

from tracex.core.errors import NotFound
from tracex.core.pagination import decode_cursor, paginate, ts_key
from tracex.modules.projects.restore import restore_project
from tracex.security import audit


@dataclass(frozen=True)
class Project:
    """One project as the domain sees it."""

    project_id: Any
    name: str
    state: str
    created_at: datetime


def as_project(row: Any) -> Project:
    """The project a row describes. Used where the caller already resolved ownership through ``project_for``."""
    return Project(project_id=row.id, name=row.name, state=row.state, created_at=row.created_at)


def name_of(conn: Connection, *, project_id: Any) -> str | None:
    """The project's name, for a report that records what the project was called when the scan ran."""
    return conn.execute(text("SELECT name FROM projects WHERE id=:p"), {"p": project_id}).scalar_one_or_none()


def create(conn: Connection, *, account_id: Any, name: str) -> Project:
    """Create an active project for one account and record the audit entry in the same transaction."""
    row = conn.execute(
        text("INSERT INTO projects(account_id,name) VALUES (:a,:n) RETURNING id,name,state,created_at"),
        {"a": account_id, "n": name}).one()
    audit.record(conn, event_type="project.create", outcome="allowed", actor_id=account_id, project_id=row.id)
    return as_project(row)


def page(conn: Connection, *, account_id: Any, size: int, cursor: str | None, secret: bytes
         ) -> tuple[list[Project], str | None]:
    """One page of an account's active projects, oldest first, with the cursor that continues it."""
    scope = f"projects:{account_id}"
    after = decode_cursor(secret, scope, cursor, 2) if cursor else None
    rows = conn.execute(
        text("SELECT id,name,state,created_at FROM projects WHERE account_id=:a AND state='active' "
             "AND (CAST(:ts AS timestamptz) IS NULL OR (created_at, id) > (CAST(:ts AS timestamptz), CAST(:id AS uuid))) "
             "ORDER BY created_at, id LIMIT :l"),
        {"a": account_id, "l": size + 1, "ts": after[0] if after else None, "id": after[1] if after else None}).all()
    found = paginate(rows, size, secret, scope, lambda r: [ts_key(r.created_at), str(r.id)])
    return [as_project(r) for r in found.rows], found.next_cursor


def rename(conn: Connection, *, project_id: Any, name: str, now: datetime, actor_id: Any) -> Project:
    """Rename one project and record the audit entry in the same transaction."""
    row = conn.execute(text("UPDATE projects SET name=:n, updated_at=:t WHERE id=:i RETURNING id,name,state,created_at"),
                       {"n": name, "t": now, "i": project_id}).one()
    audit.record(conn, event_type="project.update", outcome="allowed", actor_id=actor_id, project_id=project_id)
    return as_project(row)


def delete(conn: Connection, *, project_id: Any, now: datetime, actor_id: Any) -> None:
    """Revoke access to a project and stop the work queued under it, in one transaction and in this order.

    The project leaves ``active`` first, so every project-scoped route answers 404 from the moment this commits. The
    jobs are cancelled next and the unfinished runs after them (blueprint 06: delete stops jobs); the purge job removes
    the rows and the bytes later (``modules/projects/purge.py``). The audit entry is written last and in the same
    transaction, so a delete that could not be recorded is a delete that did not happen.
    """
    # The state change is conditional on `active` and the row lock it takes serialises two deletes of one project:
    # the second waits, re-reads the row, finds it no longer active and changes nothing, so one caller answers 202
    # and the other the 404 every project-scoped route gives once access is revoked. Without the condition both
    # would move the row and write two `project.delete` audit entries for one deletion.
    moved = conn.execute(
        text("UPDATE projects SET state='deleting', updated_at=:n WHERE id=:i AND state='active'"),
        {"n": now, "i": project_id})
    if moved.rowcount == 0:
        raise NotFound()
    conn.execute(
        text("UPDATE jobs SET state='cancelled', lease_until=NULL, updated_at=:n "
             "WHERE project_id=:i AND state IN ('queued','leased')"), {"n": now, "i": project_id})
    conn.execute(
        text("UPDATE review_runs SET state='cancelled', ended_at=COALESCE(ended_at,:n), updated_at=:n "
             "WHERE project_id=:i AND state NOT IN ('completed','partial','failed','cancelled')"),
        {"n": now, "i": project_id})
    audit.record(conn, event_type="project.delete", outcome="allowed", actor_id=actor_id, project_id=project_id)


def restore(conn: Connection, *, account_id: Any, project_id: Any, now: datetime, grace_seconds: int) -> Project:
    """Bring back a project whose restore window is still open, and record the audit entry with it.

    ``NotFound`` for anything the caller does not own, never owned or that is already purged; ``Gone`` when the window
    has closed. The window itself is decided in ``modules/projects/restore.py``.
    """
    row = restore_project(conn, account_id, project_id, now, grace_seconds=grace_seconds)
    audit.record(conn, event_type="project.restore", outcome="allowed", actor_id=account_id, project_id=row.id)
    return as_project(row)
