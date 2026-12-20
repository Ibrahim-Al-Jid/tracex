"""The evidence page for one scan: each row's locator and content digest, and never its text.

Both the page and one row of it are here: a reader looking for the evidence endpoints finds all of them, and the
authorization matrix spells the split out once instead of twice.
"""

from __future__ import annotations

from typing import Any

from fastapi import Depends, FastAPI, Query
from pydantic import BaseModel
from sqlalchemy import Connection

from tracex.api.deps import Deps
from tracex.api.schemas.evidence import EvidenceOut
from tracex.core.pagination import page_size
from tracex.modules.findings import service as findings
from tracex.modules.reviews.service import find_evidence, find_scan
from tracex.security.authorization import Principal


class EvidenceListOut(BaseModel):
    items: list[EvidenceOut]
    next_cursor: str | None


def register(app: FastAPI, d: Deps) -> None:
    principal_dep, conn_dep, project_for = d.principal_dep, d.conn_dep, d.project_for
    limits, secret = d.limits, d.secret

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/evidence", response_model=EvidenceListOut)
    def list_evidence(project_id: str, scan_id: str, p: Principal = Depends(principal_dep),
                      conn: Connection = Depends(conn_dep, scope="function"), limit: int | None = Query(default=None, ge=1),
                      cursor: str | None = None) -> dict[str, Any]:
        proj = project_for(conn, p, project_id)
        v = find_scan(conn, proj.id, scan_id)
        rows, next_cursor = findings.page_evidence(conn, project_id=proj.id, run_id=v.run_id,
                                                   size=page_size(limits, limit), cursor=cursor, secret=secret)
        # Locators and digests only; this route has no snippet to return, the report body carries it.
        return {"items": [{"id": str(e.evidence_id), "locator": e.locator, "content_digest": e.content_digest,
                           "source_kind": e.source_kind} for e in rows], "next_cursor": next_cursor}

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/evidence/{evidence_id}", response_model=EvidenceOut)
    def get_evidence(project_id: str, scan_id: str, evidence_id: str, p: Principal = Depends(principal_dep),
                     conn: Connection = Depends(conn_dep, scope="function")) -> EvidenceOut:
        proj = project_for(conn, p, project_id)
        scan = find_scan(conn, proj.id, scan_id)
        e = find_evidence(conn, project_id=proj.id, scan=scan, evidence_id=evidence_id)
        return EvidenceOut(id=e.evidence_id, locator=e.locator, content_digest=e.content_digest,
                           source_kind=e.source_kind)
