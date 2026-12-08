# Foundation 0 reference slice extended in Phase 1. See docs/foundation/phase-boundary.md
"""Findings, evidence and export routes, until each has its own module. Registered by ``create_app``."""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Callable
from typing import Any, Literal

from fastapi import Depends, FastAPI, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import Connection

from tracex.api import idempotency
from tracex.core.errors import NotFound, Unprocessable
from tracex.core.ids import parse_id
from tracex.core.limits import Limits
from tracex.core.pagination import page_size
from tracex.modules.findings import service as findings
from tracex.modules.reviews import report
from tracex.modules.risk.overrides import OverrideError, set_override
from tracex.security.authorization import Principal

log = logging.getLogger(__name__)
class OverrideIn(BaseModel):
    priority: Literal["P0", "P1", "P2", "P3", "excluded"] | None  # null removes the override
    reason: str = Field(min_length=3, max_length=500)


class EvidenceOut(BaseModel):
    id: str
    locator: dict[str, Any]  # the structured locator as stored (file and line); this row carries no snippet
    content_digest: str
    source_kind: str


class FindingOut(BaseModel):
    finding_id: str
    occurrence_id: str
    weakness_id: str
    validation_state: str
    observation_state: str
    severity: str
    priority: str
    confidence: str | None  # the policy's band ("low", "medium", "high"), not a number
    score: float | None
    evidence: list[EvidenceOut]


class FindingListOut(BaseModel):
    items: list[FindingOut]
    next_cursor: str | None
    scan_state: str


class EvidenceListOut(BaseModel):
    items: list[EvidenceOut]
    next_cursor: str | None


class OverrideOut(BaseModel):
    finding_id: str
    priority: str | None
    reason: str
    applies_from: str


def register(app: FastAPI, *, principal_dep: Callable[..., Principal], conn_dep: Callable[..., Any],
             project_for: Callable[..., Any], scan_view: Callable[..., Any], limits: Limits,
             cursor_secret: bytes, secret: bytes, audit_denied: Callable[..., None]) -> None:

    def finding_view(f: findings.Finding) -> dict[str, Any]:
        """The public shape of one finding. Locators and digests only: the findings API and the evidence explorer return locators and digests; the report body stores the snippet and the PDF prints it."""
        return {
            "finding_id": str(f.finding_id), "occurrence_id": str(f.occurrence_id), "weakness_id": f.weakness_id,
            "validation_state": f.validation_state, "observation_state": f.observation_state,
            "severity": f.severity, "priority": f.priority, "confidence": f.confidence, "score": f.score,
            "evidence": [{"id": str(e.evidence_id), "locator": e.locator, "content_digest": e.content_digest,
                          "source_kind": e.source_kind} for e in f.evidence],
        }

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/findings", response_model=FindingListOut)
    def list_findings(project_id: str, scan_id: str, p: Principal = Depends(principal_dep),
                      conn: Connection = Depends(conn_dep, scope="function"), limit: int | None = Query(default=None, ge=1),
                      cursor: str | None = None) -> dict[str, Any]:
        proj = project_for(conn, p, project_id)
        v = scan_view(conn, proj.id, scan_id)
        rows, next_cursor = findings.page(conn, project_id=proj.id, run_id=v.run_id, size=page_size(limits, limit),
                                          cursor=cursor, secret=cursor_secret)
        return {"items": [finding_view(f) for f in rows], "next_cursor": next_cursor, "scan_state": v.state}

    @app.put("/v1/projects/{project_id}/findings/{finding_id}/override", response_model=OverrideOut)
    def override_finding(project_id: str, finding_id: str, body: OverrideIn, idempotency_key: idempotency.IdempotencyKey,
                         p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> Any:
        """The project owner sets, changes or removes the priority of one finding, with a reason (risk-policy-3).

        It is recorded as a new row and applies to the assessments of later scans. A stored assessment is never edited.
        """
        proj = project_for(conn, p, project_id)
        fid = parse_id(finding_id)
        if fid is None:
            raise NotFound()
        reason = body.reason.strip()
        done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="finding.override", key=idempotency_key,
                                 project_id=proj.id, payload={"finding_id": str(fid), "priority": body.priority, "reason": reason})
        if (stored := done.stored()) is not None:
            return done.replay(stored)
        try:
            set_override(conn, proj.id, fid, body.priority, reason, p.account_id)
        except OverrideError as exc:
            if "not found" in str(exc):
                raise NotFound() from exc
            raise Unprocessable(str(exc)) from exc
        view = {"finding_id": str(fid), "priority": body.priority, "reason": reason, "applies_from": "next_scan"}
        done.record(status_code=200, body=view)
        return view

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/evidence", response_model=EvidenceListOut)
    def list_evidence(project_id: str, scan_id: str, p: Principal = Depends(principal_dep),
                      conn: Connection = Depends(conn_dep, scope="function"), limit: int | None = Query(default=None, ge=1),
                      cursor: str | None = None) -> dict[str, Any]:
        proj = project_for(conn, p, project_id)
        v = scan_view(conn, proj.id, scan_id)
        rows, next_cursor = findings.page_evidence(conn, project_id=proj.id, run_id=v.run_id,
                                                   size=page_size(limits, limit), cursor=cursor, secret=cursor_secret)
        # Locators and digests only; this route has no snippet to return, the report body carries it.
        return {"items": [{"id": str(e.evidence_id), "locator": e.locator, "content_digest": e.content_digest,
                           "source_kind": e.source_kind} for e in rows], "next_cursor": next_cursor}

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/findings/{finding_id}", response_model=FindingOut)
    def get_finding(project_id: str, scan_id: str, finding_id: str, p: Principal = Depends(principal_dep),
                    conn: Connection = Depends(conn_dep, scope="function")) -> dict[str, Any]:
        proj = project_for(conn, p, project_id)
        v = scan_view(conn, proj.id, scan_id)
        # One finding is one row plus its evidence: the run's other findings are never read for this route.
        return finding_view(findings.find(conn, project_id=proj.id, run_id=v.run_id,
                                          finding_id=parse_id(finding_id) or uuid.UUID(int=0)))

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/export", response_class=JSONResponse)
    def export_json(project_id: str, scan_id: str, p: Principal = Depends(principal_dep),
                    conn: Connection = Depends(conn_dep, scope="function")) -> Response:
        proj = project_for(conn, p, project_id)
        v = scan_view(conn, proj.id, scan_id)
        # Built from the stored report only: no findings or coverage table is read here.
        document = report.export(conn, project_id=proj.id, run_id=v.run_id, public_state=v.state,
                                 review_id=v.review_id, actor_id=p.account_id, audit_denied=audit_denied)
        return Response(content=json.dumps(document.content, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                        media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{document.filename}"'})

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/report.pdf")
    def export_pdf(project_id: str, scan_id: str, p: Principal = Depends(principal_dep),
                   conn: Connection = Depends(conn_dep, scope="function")) -> Response:
        proj = project_for(conn, p, project_id)
        v = scan_view(conn, proj.id, scan_id)
        # The same stored body the JSON export reads, laid out on paper: no finding, coverage or project row is read.
        document = report.pdf(conn, project_id=proj.id, run_id=v.run_id, public_state=v.state,
                              review_id=v.review_id, actor_id=p.account_id, audit_denied=audit_denied)
        return Response(content=document.content, media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{document.filename}"'})
