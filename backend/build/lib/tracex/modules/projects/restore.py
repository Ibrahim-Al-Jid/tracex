"""Restore a deleted project inside its restore window (ADR-019, ADR-027).

Deleting a project moves it to ``deleting`` and stamps ``updated_at``. For ``project_purge_grace_seconds`` (48 hours)
nothing is destroyed, and the owner can bring the project back. After that the purge job may remove it at any
moment, so the window is the only promise the product makes.

The window is judged exactly as the purge judges it, from the same stamp and the same length:

* restore is allowed while ``now < updated_at + grace``;
* the purge only acts when ``updated_at <= now - grace``, that is ``now >= updated_at + grace``.

The two never overlap. The row is read with ``FOR UPDATE``, the lock the purge also takes, so a restore and a purge
that start together are serialised and the second one sees the first one's result.

What a restore does not undo: the delete cancelled the project's queued and leased jobs and its unfinished runs.
Those stay cancelled. Everything stored (assets, artifacts, finished runs, findings, reports, stored bytes) was
never touched, so it is all back as it was.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Connection, text

from tracex.core.errors import Gone, NotFound


def restore_project(conn: Connection, account_id: uuid.UUID, project_id: uuid.UUID, now: datetime,
                    *, grace_seconds: int) -> Any:
    """Return the project to ``active``. ``NotFound`` for a project that is not the caller's, never existed, is
    already purged or is not deleted; ``Gone`` when it is the caller's deleted project but the window has closed."""
    row = conn.execute(
        text("SELECT id, name, state, created_at, updated_at FROM projects WHERE id = :p AND account_id = :a FOR UPDATE"),
        {"p": project_id, "a": account_id},
    ).first()
    if row is None or row.state != "deleting":
        raise NotFound()
    if now >= row.updated_at + timedelta(seconds=grace_seconds):
        raise Gone("The restore window for this project has closed.", code="restore_window_closed")
    return conn.execute(
        text("UPDATE projects SET state = 'active', updated_at = :n WHERE id = :p RETURNING id, name, state, created_at"),
        {"n": now, "p": project_id},
    ).one()
