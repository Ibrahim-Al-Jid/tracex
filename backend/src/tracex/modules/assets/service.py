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

from tracex.core.errors import Conflict, NotFound
from tracex.core.ids import parse_id
from tracex.core.pagination import decode_cursor, paginate, ts_key


@dataclass(frozen=True)
class Asset:
    """One asset as the domain sees it."""

    asset_id: Any
    identifier: str
    kind: str
    created_at: datetime | None = None


def owned(conn: Connection, *, project_id: Any, asset_id: str) -> Asset:
    """The asset a project holds under that id.

    An id that is malformed, belongs to another project, or does not exist is the same answer: not found. A project
    never learns that an asset it does not own exists.
    """
    aid = parse_id(asset_id)
    row = conn.execute(text("SELECT id,identifier,kind FROM assets WHERE id=:a AND project_id=:p"),
                       {"a": aid, "p": project_id}).first() if aid else None
    if row is None:
        raise NotFound()
    return Asset(asset_id=row.id, identifier=row.identifier, kind=row.kind)


def create(conn: Connection, *, project_id: Any, identifier: str) -> Asset:
    """Add a source asset, or raise ``Conflict`` when the project already has one under that identifier."""
    row = conn.execute(
        text("INSERT INTO assets(project_id,kind,identifier) VALUES (:p,'source',:i) "
             "ON CONFLICT (project_id,kind,identifier) DO NOTHING RETURNING id"),
        {"p": project_id, "i": identifier}).first()
    if row is None:
        raise Conflict("An asset with this identifier already exists.")
    return Asset(asset_id=row.id, identifier=identifier, kind="source")


def page(conn: Connection, *, project_id: Any, size: int, cursor: str | None, secret: bytes
         ) -> tuple[list[Asset], str | None]:
    """One page of a project's assets, oldest first, with the cursor that continues it."""
    scope = f"assets:{project_id}"
    after = decode_cursor(secret, scope, cursor, 2) if cursor else None
    rows = conn.execute(
        text("SELECT id,kind,identifier,created_at FROM assets WHERE project_id=:p "
             "AND (CAST(:ts AS timestamptz) IS NULL OR (created_at, id) > (CAST(:ts AS timestamptz), CAST(:id AS uuid))) "
             "ORDER BY created_at,id LIMIT :l"),
        {"p": project_id, "l": size + 1, "ts": after[0] if after else None,
         "id": after[1] if after else None}).all()
    found = paginate(rows, size, secret, scope, lambda r: [ts_key(r.created_at), str(r.id)])
    return [Asset(asset_id=r.id, identifier=r.identifier, kind=r.kind, created_at=r.created_at)
            for r in found.rows], found.next_cursor
