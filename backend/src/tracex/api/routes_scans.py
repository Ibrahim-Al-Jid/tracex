# Foundation 0 reference slice extended in Phase 1. See docs/foundation/phase-boundary.md
"""Scan routes: create with an Idempotency-Key, list, status, cancel, findings, evidence, report."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from typing import Any

from fastapi import Depends, FastAPI, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import Connection

from tracex.api import idempotency
from tracex.api.deps import Deps
from tracex.core.errors import Unprocessable
from tracex.core.pagination import page_size
from tracex.intelligence.models.gateway import ModelConnection, ModelGateway
from tracex.modules.assets import service as assets
from tracex.modules.model_connections.verification import owned_connection
from tracex.modules.reviews import service
from tracex.security.authorization import Principal

log = logging.getLogger("tracex.api")
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class ScanIn(BaseModel):
    asset_id: str
    model_connection_id: str | None = None  # opt in to model analysis with one of the caller's ready connections
    model_id: str | None = Field(default=None, min_length=1, max_length=200)


class StageOut(BaseModel):
    stage: str
    label: str
    state: str  # queued | running | completed | skipped | failed | cancelled
    message: str | None
    reason_code: str | None
    started_at: str | None
    ended_at: str | None


class AgentOut(BaseModel):
    agent_id: str
    name: str
    state: str  # queued | running | completed | skipped | failed | cancelled
    reason_code: str | None
    message: str | None
    started_at: str | None
    ended_at: str | None
    model_calls: int
    tokens: int


class FailureOut(BaseModel):
    stage: str
    code: str
    message: str


class CoverageRecordOut(BaseModel):
    check_id: str
    state: str
    reason: str | None
    eligible_count: int
    reviewed_count: int
    # The config file the check's tool ran with, when it runs with one. Absent from a report published before the
    # column existed, which is why it is optional rather than defaulted to a path.
    config_path: str | None = None


class CoverageOut(BaseModel):
    counts: dict[str, int]
    records: list[CoverageRecordOut]


class ScanOut(BaseModel):
    scan_id: str
    state: str  # queued | running | completed | partial | failed | cancelled
    message: str
    ended_at: str | None


class ActivityOut(BaseModel):
    unit: str
    label: str
    state: str  # queued | running | completed | skipped | failed | cancelled
    reason_code: str | None
    message: str | None
    attempts: int
    started_at: str | None
    ended_at: str | None


class StatusOut(BaseModel):
    scan_id: str
    state: str  # queued | running | completed | partial | failed | cancelled
    message: str
    partial: bool
    started_at: str | None
    ended_at: str | None
    failure: FailureOut | None
    stages: list[StageOut]
    agents: list[AgentOut]  # specialist and reviewer runs, empty when no model analysis ran
    activity: list[ActivityOut]  # persisted model-unit activity of the run (D6, TRX-05); empty before specialist units exist
    coverage: CoverageOut | None  # null until a report is published
    report_available: bool


class ScanCreatedOut(BaseModel):
    scan_id: str


class ScanListOut(BaseModel):
    items: list[ScanOut]
    next_cursor: str | None


class ScanCancelledOut(BaseModel):
    state: str


class EvidenceOut(BaseModel):
    id: str
    # The locator is the evidence's coordinates inside the artifact, and its keys follow the analyzer that produced it:
    # a code finding carries path/start_line/end_line, a dependency carries path/package/version/ecosystem/advisory_id.
    # It stays an open object because a fixed model here would either drop a kind's coordinates or invent fields the
    # producing tool never set.
    locator: dict[str, Any]
    content_digest: str
    source_kind: str


def _iso(v: datetime | None) -> str | None:
    return v.isoformat() if v else None


def register(app: FastAPI, d: Deps, gateway: ModelGateway) -> None:
    limits, now, limiter, project_for, principal_dep, conn_dep = d.limits, d.now, d.limiter, d.project_for, d.principal_dep, d.conn_dep
    secret = d.secret

    @app.post("/v1/projects/{project_id}/scans", status_code=202, response_model=ScanCreatedOut)
    def create_scan(project_id: str, body: ScanIn, idempotency_key: idempotency.IdempotencyKey,
                    p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> Any:
        proj = project_for(conn, p, project_id)
        asset = assets.owned(conn, project_id=proj.id, asset_id=body.asset_id)
        # The catalogue is a provider round trip, so it is read before the account row is locked. Sign-in takes the same
        # row FOR UPDATE (identity.service.sign_in), so a slow provider inside the lock would hold every login for this
        # account behind it. A replayed request repeats the lookup: that costs a provider call, never a wrong scan.
        selected = None
        if body.model_id is not None:
            if body.model_connection_id is None:
                raise Unprocessable("Select a model connection first.")
            row = owned_connection(conn, p.account_id, body.model_connection_id)
            connection = ModelConnection(row.provider, row.secret_ref, row.status, id=row.id, account_id=p.account_id)
            profile = asyncio.run(gateway.catalogue(connection)).get(body.model_id)
            if profile is None:
                raise Unprocessable("This model is no longer available for the connection.")
            selected = {"id": body.model_id, "profile": profile.model_dump(mode="json")}
        service.lock_account(conn, p.account_id)  # before the key is read: two retries must not both miss it
        done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="scan.create",
                                 key=idempotency_key, project_id=proj.id, payload={
                                     "asset_id": str(asset.asset_id), "model_connection_id": body.model_connection_id,
                                     **({"model_id": body.model_id} if body.model_id is not None else {}),
                                 })
        if (stored := done.stored()) is not None:
            return done.replay(stored)
        rid = service.create(conn, account_id=p.account_id, project_id=proj.id, asset_id=asset.asset_id, limits=limits,
                             limiter=limiter, digest=done.digest, key=idempotency_key,
                             model_connection_id=body.model_connection_id, selected_model=selected)
        view = ScanCreatedOut(scan_id=str(rid))
        done.record(status_code=202, body=view.model_dump())
        return view

    @app.get("/v1/projects/{project_id}/scans", response_model=ScanListOut)
    def list_scans(project_id: str, limit: int | None = Query(default=None, ge=1), cursor: str | None = None,
                   p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> ScanListOut:
        proj = project_for(conn, p, project_id)
        items, next_cursor = service.page(conn, project_id=proj.id, size=page_size(limits, limit), cursor=cursor,
                                          secret=secret)
        return ScanListOut(
            items=[ScanOut(scan_id=i.scan_id, state=i.state, message=i.message, ended_at=_iso(i.ended_at)) for i in items],
            next_cursor=next_cursor)

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/status", response_model=StatusOut)
    def get_scan_status(project_id: str, scan_id: str, p: Principal = Depends(principal_dep),
                        conn: Connection = Depends(conn_dep, scope="function")) -> StatusOut:
        proj = project_for(conn, p, project_id)
        scan = service.find_scan(conn, proj.id, scan_id)
        s = service.status(conn, project_id=proj.id, scan=scan, audit_denied=d.audit_denied, actor_id=p.account_id)
        return StatusOut(
            scan_id=str(s.scan.review_id), state=s.scan.state, message=s.message, partial=s.partial,
            started_at=_iso(s.scan.started_at), ended_at=_iso(s.scan.ended_at),
            failure=FailureOut(**s.failure) if s.failure is not None else None,
            stages=[StageOut(**stage) for stage in s.stages],
            agents=[AgentOut(**agent) for agent in s.agents],
            activity=[ActivityOut(**item) for item in s.activity],
            coverage=CoverageOut.model_validate(s.coverage) if s.coverage is not None else None,
            report_available=s.report_available)

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/evidence/{evidence_id}", response_model=EvidenceOut)
    def get_evidence(project_id: str, scan_id: str, evidence_id: str, p: Principal = Depends(principal_dep),
                     conn: Connection = Depends(conn_dep, scope="function")) -> EvidenceOut:
        proj = project_for(conn, p, project_id)
        scan = service.find_scan(conn, proj.id, scan_id)
        e = service.find_evidence(conn, project_id=proj.id, scan=scan, evidence_id=evidence_id)
        return EvidenceOut(id=e.evidence_id, locator=e.locator, content_digest=e.content_digest,
                           source_kind=e.source_kind)

    @app.get("/v1/projects/{project_id}/scans/{scan_id}", response_model=ScanOut)
    def get_scan(project_id: str, scan_id: str, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> ScanOut:
        proj = project_for(conn, p, project_id)
        scan = service.find_scan(conn, proj.id, scan_id)
        return ScanOut(scan_id=str(scan.review_id), state=scan.state, message=scan.message, ended_at=_iso(scan.ended_at))

    @app.post("/v1/projects/{project_id}/scans/{scan_id}/cancel", status_code=202, response_model=ScanCancelledOut)
    def cancel_scan(project_id: str, scan_id: str, idempotency_key: idempotency.IdempotencyKey,
                    p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> Any:
        proj = project_for(conn, p, project_id)
        scan = service.find_scan(conn, proj.id, scan_id)
        done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="scan.cancel",
                                 key=idempotency_key, project_id=proj.id, payload={"scan_id": str(scan.review_id)})
        if (stored := done.stored()) is not None:
            return done.replay(stored)
        service.cancel(conn, project_id=proj.id, scan=scan, now=now(), actor_id=p.account_id)
        view = ScanCancelledOut(state="cancelled")
        done.record(status_code=202, body=view.model_dump())
        return view

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/report")
    def get_report(project_id: str, scan_id: str, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> Any:
        proj = project_for(conn, p, project_id)
        scan = service.find_scan(conn, proj.id, scan_id)
        body = service.report_body(conn, project_id=proj.id, scan=scan, audit_denied=d.audit_denied,
                                   actor_id=p.account_id)
        return JSONResponse(content=json.loads(body))
