"""The asset domain: the sources a project holds.

An asset is one entry in a project's list of sources, named by the user, and it is what a scan is run against. The
route module above this one owns HTTP: it resolves the principal, reads the query parameters, plays back an
idempotent retry and turns these values into response models. What an asset is, and what makes a second one a
conflict, live here, so the scan route and a test read the same rule.

Every function here writes inside the caller's transaction. Nothing opens one of its own and nothing commits.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, text

from tracex.core.errors import Conflict, NotFound, Unprocessable
from tracex.core.ids import parse_id
from tracex.core.pagination import decode_cursor, paginate, ts_key
from tracex.infrastructure.database.schema import ASSET_KINDS
from tracex.security import audit

EXPOSURES = ("unknown", "internal", "internet")
CRITICALITIES = ("unknown", "low", "medium", "high", "critical")


@dataclass(frozen=True)
class Asset:
    """One asset as the domain sees it.

    ``exposure`` and ``criticality`` are the owner's declaration, and both default to ``unknown``: code cannot prove
    internet reachability, so the declaration is the only input the risk policy has (ADR-036).
    """

    asset_id: Any
    identifier: str
    kind: str
    created_at: datetime | None = None
    exposure: str = "unknown"
    criticality: str = "unknown"


def owned(conn: Connection, *, project_id: Any, asset_id: str) -> Asset:
    """The asset a project holds under that id.

    An id that is malformed, belongs to another project, or does not exist is the same answer: not found. A project
    never learns that an asset it does not own exists.
    """
    aid = parse_id(asset_id)
    row = conn.execute(text("SELECT id,identifier,kind,exposure,criticality FROM assets WHERE id=:a AND project_id=:p"),
                       {"a": aid, "p": project_id}).first() if aid else None
    if row is None:
        raise NotFound()
    return Asset(asset_id=row.id, identifier=row.identifier, kind=row.kind, exposure=row.exposure,
                 criticality=row.criticality)


def declaration(conn: Connection, *, project_id: Any, asset_id: str) -> Any:
    """The asset declaration the risk policy reads: exposure, criticality and the name the report shows."""
    return conn.execute(text("SELECT exposure,criticality,identifier FROM assets WHERE id=:a AND project_id=:p"),
                        {"a": asset_id, "p": project_id}).first()


def declare(conn: Connection, *, project_id: Any, asset_id: str, exposure: str | None, criticality: str | None,
            actor_id: Any) -> Asset:
    """Set how the asset is reached and how important it is, as its owner declares them (ADR-036).

    Both values are optional so one can change without restating the other; a value of ``None`` leaves that field as it
    is. The change is audited, and it applies to the assessments of later scans: a stored assessment keeps what it read.
    """
    if exposure is not None and exposure not in EXPOSURES:
        raise Unprocessable(f"exposure must be one of {', '.join(EXPOSURES)}")
    if criticality is not None and criticality not in CRITICALITIES:
        raise Unprocessable(f"criticality must be one of {', '.join(CRITICALITIES)}")
    if exposure is None and criticality is None:
        raise Unprocessable("declare exposure, criticality, or both")
    asset = owned(conn, project_id=project_id, asset_id=asset_id)
    row = conn.execute(
        text("UPDATE assets SET exposure=COALESCE(:e,exposure), criticality=COALESCE(:c,criticality) "
             "WHERE id=:a AND project_id=:p RETURNING exposure,criticality"),
        {"e": exposure, "c": criticality, "a": asset.asset_id, "p": project_id}).first()
    if row is None:  # the asset was deleted between the read and the write; the caller answers as if it never existed
        raise NotFound()
    audit.record(conn, event_type="asset.declaration", outcome="allowed", actor_id=actor_id, project_id=project_id,
                 target_id=str(asset.asset_id), policy_version="risk-policy-3")
    return Asset(asset_id=asset.asset_id, identifier=asset.identifier, kind=asset.kind, created_at=asset.created_at,
                 exposure=row.exposure, criticality=row.criticality)


def create(conn: Connection, *, project_id: Any, identifier: str, kind: str = "source") -> Asset:
    """Add an asset of ``kind``, or raise ``Conflict`` when the project already has one under that identifier.

    ``kind`` is the caller's, from the vocabulary the database check and the contract both read: the row used to be
    written with ``'source'`` spelled into the statement, so an asset could only ever be one thing and the request had no
    way to say otherwise.
    """
    if kind not in ASSET_KINDS:
        raise Unprocessable(f"kind must be one of {', '.join(ASSET_KINDS)}")
    row = conn.execute(
        text("INSERT INTO assets(project_id,kind,identifier) VALUES (:p,:k,:i) "
             "ON CONFLICT (project_id,kind,identifier) DO NOTHING RETURNING id"),
        {"p": project_id, "k": kind, "i": identifier}).first()
    if row is None:
        raise Conflict("An asset with this identifier already exists.")
    return Asset(asset_id=row.id, identifier=identifier, kind=kind)


def page(conn: Connection, *, project_id: Any, size: int, cursor: str | None, secret: bytes
         ) -> tuple[list[Asset], str | None]:
    """One page of a project's assets, oldest first, with the cursor that continues it."""
    scope = f"assets:{project_id}"
    after = decode_cursor(secret, scope, cursor, 2) if cursor else None
    rows = conn.execute(
        text("SELECT id,kind,identifier,created_at,exposure,criticality FROM assets WHERE project_id=:p "
             "AND (CAST(:ts AS timestamptz) IS NULL OR (created_at, id) > (CAST(:ts AS timestamptz), CAST(:id AS uuid))) "
             "ORDER BY created_at,id LIMIT :l"),
        {"p": project_id, "l": size + 1, "ts": after[0] if after else None,
         "id": after[1] if after else None}).all()
    found = paginate(rows, size, secret, scope, lambda r: [ts_key(r.created_at), str(r.id)])
    return [Asset(asset_id=r.id, identifier=r.identifier, kind=r.kind, created_at=r.created_at,
                  exposure=r.exposure, criticality=r.criticality)
            for r in found.rows], found.next_cursor
