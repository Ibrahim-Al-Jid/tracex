# Foundation 0 reference slice extended in Phase 1. See docs/foundation/phase-boundary.md
"""Scan routes: create with an Idempotency-Key, list, status, cancel, report."""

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

from tracex.agents.models.gateway import ModelGateway
from tracex.api import idempotency
from tracex.api.deps import Deps
from tracex.core.errors import Unavailable, Unprocessable
from tracex.core.model_connections import ModelConnection
from tracex.core.pagination import page_size
from tracex.modules.assets import service as assets
from tracex.modules.model_connections.verification import owned_connection
from tracex.modules.reviews import service
from tracex.security.authorization import Principal

log = logging.getLogger("tracex.api")


class ScanIn(BaseModel):
    asset_id: str
    model_connection_id: str | None = Field(
        default=None, description="Opt in to model analysis with one of the caller's ready connections.")
    model_id: str | None = Field(
        default=None, min_length=1, max_length=200,
        description="The model to use, chosen from that connection's catalogue. Required with model_connection_id: "
                    "the scan never picks a model the caller did not choose.")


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
    snapshot_digest: str | None  # the snapshot the run published against; null until it publishes


class ScanCreatedOut(BaseModel):
    scan_id: str


class ScanListOut(BaseModel):
    items: list[ScanOut]
    next_cursor: str | None


class ScanCancelledOut(BaseModel):
    state: str


def _iso(v: datetime | None) -> str | None:
    return v.isoformat() if v else None


def register(app: FastAPI, d: Deps, gateway: ModelGateway) -> None:
    limits, now, limiter, project_for, principal_dep, conn_dep = d.limits, d.now, d.limiter, d.project_for, d.principal_dep, d.conn_dep
    secret = d.secret

    @app.post("/v1/projects/{project_id}/scans", status_code=202, response_model=ScanCreatedOut)
    async def create_scan(project_id: str, body: ScanIn, idempotency_key: idempotency.IdempotencyKey,
                          p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> Any:
        def read_target() -> tuple[Any, Any, ModelConnection | None]:
            proj = project_for(conn, p, project_id)
            asset = assets.owned(conn, project_id=proj.id, asset_id=body.asset_id)
            if body.model_connection_id is None:
                if body.model_id is not None:
                    raise Unprocessable("Select a model connection first.")
                return proj, asset, None
            if body.model_id is None:
                # A connection without a model used to fall through to the deterministic-only scan, so the scan the
                # caller asked for was not the scan they got and nothing said so. The model is the caller's choice to
                # make, and it is refused here, before anything is written.
                raise Unprocessable("Select a model for this connection.")
            row = owned_connection(conn, p.account_id, body.model_connection_id)
            return proj, asset, ModelConnection(row.provider, row.secret_ref, row.status, id=row.id, account_id=p.account_id)

        # The database work runs off the event loop, and the catalogue is awaited on it: the handler is async because the
        # catalogue is a provider round trip, not because the reads and writes are.
        proj, asset, connection = await asyncio.to_thread(read_target)
        # The catalogue is read before the account row is locked. Sign-in takes the same row FOR UPDATE
        # (identity.service.sign_in), so a slow provider inside the lock would hold every login for this account behind
        # it. A replayed request repeats the lookup: that costs a provider call, never a wrong scan.
        selected = None
        if connection is not None:
            try:
                profile = (await gateway.catalogue(connection)).get(body.model_id or "")
            except Unavailable:
                # Only the provider's model list is unreachable. The model the caller chose is still known from the
                # profile this deployment pins for the provider, so the scan is created with that model and the run
                # records where the choice came from. Nothing here picks a model the caller did not name: a name the
                # pinned profile does not know is a 503, and an explicit refusal above is never reached this way.
                pinned = gateway.profile(connection.provider)
                profile = pinned.models.get(body.model_id or "") if pinned is not None else None
                if profile is None:
                    raise Unavailable("The provider model list could not be read, and this model is not one this "
                                      "deployment pins for it. Try again when the provider answers.") from None
                selected = {"id": body.model_id, "profile": profile.model_dump(mode="json"),
                            "provenance": "pinned-from-profile"}
            else:
                if profile is None:
                    raise Unprocessable("This model is no longer available for the connection.")
                selected = {"id": body.model_id, "profile": profile.model_dump(mode="json")}

        def write() -> Any:
            service.lock_account(conn, p.account_id)  # before the key is read: two retries must not both miss it
            done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="scan.create",
                                     key=idempotency_key, project_id=proj.id, payload={
                                         "asset_id": str(asset.asset_id), "model_connection_id": body.model_connection_id,
                                         **({"model_id": body.model_id} if body.model_id is not None else {}),
                                     })
            if (stored := done.stored()) is not None:
                return done.replay(stored)
            rid = service.create(conn, account_id=p.account_id, project_id=proj.id, asset_id=asset.asset_id,
                                 limits=limits, limiter=limiter, digest=done.digest, key=idempotency_key,
                                 model_connection_id=body.model_connection_id, selected_model=selected)
            view = ScanCreatedOut(scan_id=str(rid))
            done.record(status_code=202, body=view.model_dump())
            return view

        return await asyncio.to_thread(write)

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
            report_available=s.report_available, snapshot_digest=s.snapshot_digest)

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

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/report", responses={
        200: {"description": "The stored report, exactly as it was published (ADR-050).",
              "content": {"application/json": {
                  "schema": {"$ref": "#/components/schemas/TracexReport"}}}},
    })
    def get_report(project_id: str, scan_id: str, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> Any:
        proj = project_for(conn, p, project_id)
        scan = service.find_scan(conn, proj.id, scan_id)
        body = service.report_body(conn, project_id=proj.id, scan=scan, audit_denied=d.audit_denied,
                                   actor_id=p.account_id)
        return JSONResponse(content=json.loads(body))
