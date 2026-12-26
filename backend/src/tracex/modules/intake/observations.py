"""An observation import: the records of one request, written all or none (E1.3).

A row is one record. Each row carries its own source, its own capture instant and its own content, and the digest it
records is taken over that content alone - the decision of 23 and 24 December, which supersedes ADR 056's record-set
storage model. All the rows of one request are written in one transaction, so an import is all of them or none of them.

What is built once here:

* Per-element validation. Every record needs a source, an environment and a capture time with a timezone; the request is
  refused on the first record that fails, naming its index and the reason and echoing none of its content.
* The two ceilings, measured the way they were agreed: the number of records in the request, and the sum of the
  canonical bytes of each record's content - no array punctuation counted, which is why the same number is the ceiling
  under either row shape.
* The duplicate rule: the natural key is ``(project, asset, source, captured_at)``, so the same source at the same
  capture instant is one observation. A duplicate inside the request or against a stored row is a conflict, and nothing
  is written in either case.
* The content is data. Nothing parses it for meaning, follows anything inside it, or executes any part of it.
* No ``import_id`` anywhere: not in a row, not in the answer, not in the audit.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import rfc8785
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from tracex.core.errors import Conflict, PayloadTooLarge, Unprocessable
from tracex.core.ids import parse_id
from tracex.core.pagination import decode_cursor, paginate, ts_key
from tracex.security import audit

#: One row is one record, so this is what the inherited column carries. ADR 056 described it as the number of records a
#: row's content holds; the later decision replaced that model, and the value here is the one that is true of a row.
RECORD_COUNT_PER_ROW = 1

#: The canonical form the digest is taken over, as the row records it. One value today, and the row says which.
SERIALIZATION = "jcs-rfc8785-v1"

@dataclass(frozen=True)
class Record:
    """One observation as it arrived: what it came from, when it was captured, where, and its content."""

    source: str
    captured_at: datetime
    environment: str
    content: Any


@dataclass(frozen=True)
class StoredRow:
    """One row this import wrote, as a caller sees it. Under one row per record it is that record's row."""

    id: Any
    source: str
    captured_at: datetime
    environment: str
    record_count: int
    content_bytes: int
    content_digest: str
    created_at: datetime | None = None


def canonical(content: Any) -> bytes:
    """The bytes this content is measured and digested as, in the one canonical form the row names."""
    return rfc8785.dumps(content)


def validate(records: list[Record]) -> None:
    """Refuse the whole request on the first record that is unusable, naming its index and echoing none of it.

    The index is the record's position in the request, so a caller can point at the element without the server ever
    repeating what that element held - the import boundary's promise about an instruction-bearing payload.
    """
    seen: set[tuple[str, datetime]] = set()
    for index, record in enumerate(records):
        if not record.source.strip():
            raise Unprocessable(f"Record {index} has no source.")
        if not record.environment.strip():
            raise Unprocessable(f"Record {index} has no environment.")
        if record.captured_at.tzinfo is None:
            raise Unprocessable(f"Record {index} has no timezone on its capture time; a local time names no instant.")
        key = (record.source, record.captured_at)
        if key in seen:
            raise Conflict(f"Record {index} repeats a source and capture time the request already carries.")
        seen.add(key)


def measure(records: list[Record], *, max_bytes: int, max_records: int) -> int:
    """Refuse a request over either ceiling, naming the limit and the value and nothing the content holds.

    Both ceilings are required and neither has a default here: the caller passes the loaded configuration, so the numbers
    have one source and no caller can silently fall back to a value the configuration does not carry. The database's own
    CHECKs stay as the backstop behind them.

    Returns the number of canonical content bytes measured, which is what the answer reports as the total.
    """
    if len(records) > max_records:
        raise PayloadTooLarge(
            f"An import carries at most {max_records} records (observations_max_records); this one carries "
            f"{len(records)}.")
    total = sum(len(canonical(record.content)) for record in records)
    if total > max_bytes:
        raise PayloadTooLarge(
            f"An import carries at most {max_bytes} bytes of content (observations_max_bytes); this one carries "
            f"{total} bytes.")
    return total


def write(conn: Connection, *, project_id: Any, asset_id: str, records: list[Record]) -> list[StoredRow]:
    """Write one row per record, all of them or none, in the caller's transaction.

    An empty request writes no row and is not an error. A duplicate natural key - the same source at the same capture
    instant for this asset - surfaces as the table's own unique violation and becomes a conflict, which rolls every row
    of this import back because the caller's transaction is the only boundary there is.
    """
    asset = _asset(conn, project_id=project_id, asset_id=asset_id)
    if not records:
        return []
    written: list[StoredRow] = []
    try:
        for record in records:
            written.append(_insert(conn, project_id=project_id, asset_id=asset.id, source=record.source,
                                   captured_at=record.captured_at, environment=record.environment,
                                   body=canonical(record.content), record_count=RECORD_COUNT_PER_ROW))
    except IntegrityError as exc:
        if "uq_imported_observations_project_asset_source_captured_at" in str(exc.orig):
            raise Conflict("An observation with this source and capture time is already imported for this asset.") \
                from None
        raise
    return written


def _asset(conn: Connection, *, project_id: Any, asset_id: str) -> Any:
    """The asset the import hangs off, or a refusal that says nothing about whether it exists elsewhere."""
    asset = conn.execute(text("SELECT id FROM assets WHERE id=:a AND project_id=:p"),
                         {"a": parse_id(asset_id), "p": project_id}).first() if parse_id(asset_id) else None
    if asset is None:
        raise Unprocessable("The asset does not exist in this project.")
    return asset


def _insert(conn: Connection, *, project_id: Any, asset_id: Any, source: str, captured_at: datetime,
            environment: str, body: bytes, record_count: int) -> StoredRow:
    """One row: the content it holds, the canonical bytes of that content, and the digest over the same bytes."""
    digest = hashlib.sha256(body).hexdigest()
    row = conn.execute(
        text("INSERT INTO imported_observations(project_id,asset_id,source,captured_at,environment,content,"
             "content_digest,content_digest_serialization,content_bytes,record_count) "
             "VALUES (:p,:a,:s,:t,:e,CAST(:c AS jsonb),:d,:ser,:b,:n) RETURNING id, created_at"),
        {"p": project_id, "a": asset_id, "s": source, "t": captured_at, "e": environment,
         "c": body.decode("utf-8"), "d": digest, "ser": SERIALIZATION, "b": len(body), "n": record_count}).first()
    if row is None:  # pragma: no cover - the insert either returns the row or raises
        raise Unprocessable("The observation could not be written.")
    return StoredRow(id=row.id, source=source, captured_at=captured_at, environment=environment,
                     record_count=record_count, content_bytes=len(body), content_digest=digest,
                     created_at=row.created_at)


def audit_import(conn: Connection, *, project_id: Any, actor_id: Any, asset_id: Any) -> None:
    """The one initial-success audit row an accepted import writes.

    Exactly one row per request, whatever the row shape, and no row ids in it. The audit table carries the actor, the
    project, a target and the request id; it has no column for a record count or a fingerprint, so those two parts of
    the agreed shape are recorded by the rows themselves and by the idempotency record rather than here. That gap is
    theirs to close if they want it in the audit row, and it is named rather than papered over.
    """
    audit.record(conn, event_type="observation.import", outcome="allowed", actor_id=actor_id, project_id=project_id,
                 target_id=str(asset_id), policy_version="e1.3")


def page(conn: Connection, *, project_id: Any, asset_id: Any, size: int, cursor: str | None, secret: bytes
         ) -> tuple[list[StoredRow], str | None]:
    """One page of the observations imported against one asset, oldest capture first, with its cursor.

    Ordered by ``(captured_at, id)`` rather than by when the row was written: the list answers what was observed, so the
    source's own clock is what a reader sorts by, and the id breaks a tie between two records captured in the same
    instant. The cursor is bound to this asset and this project, so a cursor from another asset's list is refused rather
    than answered with rows the caller did not ask for. Content is not read here: a list is an index, and each row
    carries the facts that say which observation a reader is looking at.
    """
    scope = f"observations:{project_id}:{asset_id}"
    after = decode_cursor(secret, scope, cursor, 2) if cursor else None
    rows = conn.execute(
        text("SELECT id,source,captured_at,environment,record_count,content_bytes,content_digest,created_at "
             "FROM imported_observations WHERE project_id=:p AND asset_id=:a "
             "AND (CAST(:ts AS timestamptz) IS NULL OR (captured_at, id) > (CAST(:ts AS timestamptz), CAST(:id AS uuid))) "
             "ORDER BY captured_at,id LIMIT :l"),
        {"p": project_id, "a": asset_id, "l": size + 1, "ts": after[0] if after else None,
         "id": after[1] if after else None}).all()
    found = paginate(rows, size, secret, scope, lambda r: [ts_key(r.captured_at), str(r.id)])
    return [StoredRow(id=r.id, source=r.source, captured_at=r.captured_at, environment=r.environment,
                      record_count=r.record_count, content_bytes=r.content_bytes, content_digest=r.content_digest,
                      created_at=r.created_at) for r in found.rows], found.next_cursor
