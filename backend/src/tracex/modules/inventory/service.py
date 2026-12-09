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

import json
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from typing import Any

from sqlalchemy import Connection, text

from tracex.core.pagination import decode_cursor, paginate
from tracex.deterministic.catalog import load_registry
from tracex.modules.ingestion.snapshot import SnapshotFile
from tracex.modules.reviews.coverage import eligible_files


def record_snapshot(conn: Connection, *, project_id: Any, artifact_version_id: Any, normalized_digest: str,
                    exclusions: list[str]) -> Any:
    """Record the snapshot a run published against, and return its id."""
    return conn.execute(
        text("INSERT INTO source_snapshots(project_id,artifact_version_id,normalized_digest,exclusions) "
             "VALUES (:p,:a,:d,CAST(:x AS jsonb)) RETURNING id"),
        {"p": project_id, "a": artifact_version_id, "d": normalized_digest,
         "x": json.dumps(exclusions)}).scalar_one()


@dataclass(frozen=True)
class Snapshot:
    id: Any
    normalized_digest: str
    created_at: datetime
    #: What the scan left out, with the reason: the plan's exclusions and the snapshot's own (a nested archive it did
    #: not open). Stored on the snapshot row, so this is what the run decided, not a second computation.
    exclusions: list[dict[str, str]]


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
        text("SELECT id, normalized_digest, created_at, exclusions FROM source_snapshots "
             "WHERE project_id=:p AND artifact_version_id=:a ORDER BY created_at DESC, id DESC LIMIT 1"),
        {"p": project_id, "a": artifact_version_id},
    ).first()
    if row is None:
        return None
    return Snapshot(id=row.id, normalized_digest=row.normalized_digest, created_at=row.created_at,
                    exclusions=list(row.exclusions or []))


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


@lru_cache(maxsize=1)
def _capabilities() -> dict[str, dict[str, Any]]:
    """The registered capabilities, read once per process: they are files on disk, not per-request state."""
    return load_registry().capabilities


def eligible_capabilities(path: str, language: str | None) -> list[str]:
    """The registered capabilities that apply to one file, in registry order.

    The rule is the coverage rule itself (``modules.reviews.coverage.eligible_files``), called with the one file, so the
    inventory cannot disagree with the coverage the report shows: a capability that names lockfiles applies by file
    name, every other one applies by language.
    """
    one = SnapshotFile(path=path, digest="", size=0, language=language)
    return [check_id for check_id, cap in sorted(_capabilities().items())
            if cap.get("languages") and eligible_files(cap, [one])]
