"""The artifact inventory route: what one scan stored for one artifact version (Phase 1, Z1).

The rows are written by the scan (``modules/code_intelligence/persist.py``) and read here through
``modules/inventory/service.py``. The route is a read: no model, no tool, no object store access.
"""

from __future__ import annotations

from typing import Any

from fastapi import Depends, FastAPI, Query
from pydantic import BaseModel
from sqlalchemy import Connection, text

from tracex.api.deps import Deps
from tracex.core.errors import NotFound
from tracex.core.ids import parse_id
from tracex.core.pagination import page_size
from tracex.modules.inventory import service as inventory
from tracex.security.authorization import Principal


class InventoryFileOut(BaseModel):
    path: str
    digest: str
    language: str | None
    parse_state: str
    #: The registered capabilities that apply to this file, by check id. Empty when none does, which is why a file can
    #: be in the inventory and still not be reviewed by anything.
    eligible_capabilities: list[str]


class ExclusionOut(BaseModel):
    """One path the scan left out, and why. ``reason`` is the code the scan wrote, not prose."""

    path: str
    reason: str


class SnapshotOut(BaseModel):
    id: str
    normalized_digest: str
    created_at: str


class InventoryOut(BaseModel):
    """The inventory of one artifact version.

    ``snapshot`` is null when no scan has read the version yet, which is different from a snapshot that indexed no
    file: the first says nothing ran, the second says a run read the archive and found nothing it could index.
    """

    artifact_version_id: str
    snapshot: SnapshotOut | None
    items: list[InventoryFileOut]
    next_cursor: str | None
    #: What the scan excluded, with the reason, so the view can say what was not looked at instead of only what was.
    exclusions: list[ExclusionOut]


def _artifact_version(conn: Connection, project_id: Any, artifact_version_id: str) -> Any:
    """The version id, or 404 when it is not this project's. Another project's version is the same 404 as a missing one."""
    version = parse_id(artifact_version_id)
    if version is None:
        raise NotFound()
    row = conn.execute(
        text("SELECT id FROM artifact_versions WHERE id=:v AND project_id=:p"),
        {"v": version, "p": project_id},
    ).first()
    if row is None:
        raise NotFound()
    return row.id


def register(app: FastAPI, d: Deps) -> None:
    limits, project_for, principal_dep, conn_dep, secret = d.limits, d.project_for, d.principal_dep, d.conn_dep, d.secret

    @app.get("/v1/projects/{project_id}/artifacts/{artifact_version_id}/inventory", response_model=InventoryOut)
    def get_inventory(project_id: str, artifact_version_id: str, p: Principal = Depends(principal_dep),
                      conn: Connection = Depends(conn_dep, scope="function"), limit: int | None = Query(default=None, ge=1),
                      cursor: str | None = None) -> InventoryOut:
        proj = project_for(conn, p, project_id)
        version = _artifact_version(conn, proj.id, artifact_version_id)
        snapshot = inventory.latest_snapshot(conn, project_id=proj.id, artifact_version_id=version)
        if snapshot is None:
            return InventoryOut(artifact_version_id=str(version), snapshot=None, items=[], next_cursor=None,
                                exclusions=[])
        # The cursor is bound to this account, project and version, so a cursor from another list or another
        # account is refused instead of walking someone else's rows (ADR-022).
        scope = f"inventory:{p.account_id}:{proj.id}:{version}"
        files, next_cursor = inventory.page(conn, project_id=proj.id, snapshot_id=snapshot.id,
                                            size=page_size(limits, limit), cursor=cursor, secret=secret, scope=scope)
        return InventoryOut(
            artifact_version_id=str(version),
            snapshot=SnapshotOut(id=str(snapshot.id), normalized_digest=snapshot.normalized_digest,
                                 created_at=snapshot.created_at.isoformat()),
            items=[InventoryFileOut(path=f.path, digest=f.digest, language=f.language, parse_state=f.parse_state,
                                    eligible_capabilities=inventory.eligible_capabilities(f.path, f.language))
                   for f in files],
            next_cursor=next_cursor,
            exclusions=[ExclusionOut(path=e.get("path", ""), reason=e.get("reason", "")) for e in snapshot.exclusions],
        )
