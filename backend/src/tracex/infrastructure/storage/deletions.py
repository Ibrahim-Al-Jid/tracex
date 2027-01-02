"""Durable, version-specific cleanup for references detached from their owner.

Enqueue inside the owner's database transaction. The maintenance pass deletes bytes only after commit,
then acknowledges the work. Losing a worker at either boundary is safe because deleting twice is safe.
"""

from __future__ import annotations

import logging
from typing import Any, Literal

from sqlalchemy import Connection, Engine, text

from tracex.infrastructure.storage.objects import ObjectStore, ObjectStoreError

log = logging.getLogger("tracex.maintenance")
Kind = Literal["raw diagnostic", "export", "cache"]


def enqueue(conn: Connection, project_id: Any, ref: str, kind: Kind) -> None:
    key, _, version = ref.partition("@")
    if not version and kind == "export":
        return  # JSON and SARIF are inline. File-backed exports carry a version.
    if not key.startswith(f"projects/{project_id}/") or not version:
        raise ValueError("refusing to detach an unversioned or cross-project object")
    conn.execute(
        text("INSERT INTO pending_object_deletions(project_id, object_ref, kind) VALUES (:p, :ref, :kind) "
             "ON CONFLICT (project_id, object_ref) DO NOTHING"),
        {"p": project_id, "ref": ref, "kind": kind},
    )


def drain(engine: Engine, store: ObjectStore, kind: Kind, limit: int) -> int:
    """Try a bounded batch, moving failures behind untried work. No database locks span storage calls."""
    with engine.begin() as conn:
        rows = conn.execute(
            text("WITH pending AS (SELECT project_id, object_ref FROM pending_object_deletions "
                 "WHERE kind=:kind ORDER BY last_attempt_at, project_id, object_ref LIMIT :limit FOR UPDATE SKIP LOCKED) "
                 "UPDATE pending_object_deletions d SET last_attempt_at=clock_timestamp() FROM pending p "
                 "WHERE (d.project_id,d.object_ref)=(p.project_id,p.object_ref) RETURNING d.project_id,d.object_ref"),
            {"kind": kind, "limit": limit},
        ).all()
    completed = []
    for row in rows:
        key, version = row.object_ref.split("@", 1)
        try:
            store.delete_version(key, version)
        except (ObjectStoreError, OSError):
            log.warning("%s object could not be removed", kind, extra={"fields": {"key": key}})
        else:
            completed.append({"p": row.project_id, "ref": row.object_ref})
    if completed:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM pending_object_deletions WHERE project_id=:p AND object_ref=:ref"), completed)
    return len(completed)
