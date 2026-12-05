"""Read back the inventory a scan stored: one snapshot's indexed files, one keyset page at a time.

A scan writes one ``indexed_files`` row per file it read when it publishes (``modules/code_intelligence/persist.py``),
next to the symbols and edges it derived. Nothing exposed those rows, so the web app could not show what a review
actually looked at: the report says how many files were covered, never which ones. This module answers that question
from the stored rows and never from the archive, so it reports what the run really indexed, including the files whose
parse failed and why they are marked that way.

The order is the path, which is unique inside a snapshot (``uq_indexed_files_snapshot_id_path``), so a keyset cursor
on it has no ties and no gaps, and the cost of a page does not grow with the page number (ADR-022).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, text

from tracex.core.pagination import decode_cursor, paginate


@dataclass(frozen=True)
class Snapshot:
    id: Any
    normalized_digest: str
    created_at: datetime


@dataclass(frozen=True)
class InventoryFile:
    path: str
    digest: str
    language: str | None
    parse_state: str


def latest_snapshot(conn: Connection, *, project_id: Any, artifact_version_id: Any) -> Snapshot | None:
    """The most recent snapshot of one artifact version, or None when no scan has read it yet.

    A version can be read more than once (a re-scan of the same bytes is a new snapshot), so the newest one is the
    inventory of what the last run saw. Old snapshots stay for the reports that point at them.
    """
    row = conn.execute(
        text("SELECT id, normalized_digest, created_at FROM source_snapshots "
             "WHERE project_id=:p AND artifact_version_id=:a ORDER BY created_at DESC, id DESC LIMIT 1"),
        {"p": project_id, "a": artifact_version_id},
    ).first()
    if row is None:
        return None
    return Snapshot(id=row.id, normalized_digest=row.normalized_digest, created_at=row.created_at)


def page(conn: Connection, *, project_id: Any, snapshot_id: Any, size: int, cursor: str | None, secret: bytes,
         scope: str) -> tuple[list[InventoryFile], str | None]:
    """One page of a snapshot's files, ordered by path, with the cursor that continues it."""
    after = decode_cursor(secret, scope, cursor, 1) if cursor else None
    rows = conn.execute(
        text("SELECT path, digest, language, parse_state FROM indexed_files "
             "WHERE project_id=:p AND snapshot_id=:s AND (CAST(:after AS text) IS NULL OR path > :after) "
             "ORDER BY path LIMIT :l"),
        {"p": project_id, "s": snapshot_id, "after": after[0] if after else None, "l": size + 1},
    ).all()
    found = paginate(rows, size, secret, scope, lambda r: [r.path])
    return [InventoryFile(path=r.path, digest=r.digest, language=r.language, parse_state=r.parse_state)
            for r in found.rows], found.next_cursor
