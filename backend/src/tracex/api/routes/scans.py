"""Scan routes: create with an Idempotency-Key, list, status, cancel, report."""

from __future__ import annotations

import asyncio
import hashlib
import logging
from datetime import datetime
from typing import Any

from fastapi import Depends, FastAPI, Query, Response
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
from tracex.modules.reviews import report as reports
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


#: The digest of the served report body, and the disclosure that the body was rebuilt rather than served from the row.
#: The names are the coordinator's: `TraceX-` prefixed so they cannot be confused with the `Digest` and `Content-Digest`
#: headers, and the value keeps the `sha-256:` form the rest of this codebase writes digests in.
DIGEST_HEADER = "TraceX-Report-Digest"
REGENERATED_HEADER = "TraceX-Report-Regenerated"


def _authorized_target(conn: Connection, p: Principal, project_id: str, body: ScanIn, project_for: Any,
                       ) -> tuple[Any, Any, ModelConnection | None]:
    """The project, the asset and the connection a scan request names, checked against the caller's own rows.

    Called inside the transactions the route opens on either side of the provider call, and never on the event loop.
    The model is the caller's choice to make: a connection without one, or a model without a connection, is refused
    here, before anything is written.
    """
    proj = project_for(conn, p, project_id)
    asset = assets.owned(conn, project_id=proj.id, asset_id=body.asset_id)
    if body.model_connection_id is None:
        if body.model_id is not None:
            raise Unprocessable("Select a model connection first.")
        return proj, asset, None
    if body.model_id is None:
        # A connection without a model used to fall through to the deterministic-only scan, so the scan the caller
        # asked for was not the scan they got and nothing said so.
        raise Unprocessable("Select a model for this connection.")
    row = owned_connection(conn, p.account_id, body.model_connection_id)
    return proj, asset, ModelConnection(row.provider, row.secret_ref, row.status, id=row.id, account_id=p.account_id)


def register(app: FastAPI, d: Deps, gateway: ModelGateway) -> None:
    limits, now, limiter, project_for, principal_dep, verify_principal_dep, conn_dep = (
        d.limits, d.now, d.limiter, d.project_for, d.principal_dep, d.verify_principal_dep, d.conn_dep)
    secret = d.secret

    @app.post("/v1/projects/{project_id}/scans", status_code=202, response_model=ScanCreatedOut)
    async def create_scan(project_id: str, body: ScanIn, idempotency_key: idempotency.IdempotencyKey,
                          p: Principal = Depends(verify_principal_dep)) -> Any:
        # Two short transactions, one on either side of the provider call: a transaction left open while the provider
        # answers sits idle, PostgreSQL terminates a session idle in a transaction past the deployment's bound
        # (idle_in_transaction_timeout_ms), and the write that follows the provider call then fails on a session that is
        # gone (ERR-24). The route takes no request-scoped connection for that reason, and signs the caller in on one
        # that is closed before the handler runs: `principal_dep` holds a connection of its own for the whole request.
        def read_target() -> tuple[Any, Any, ModelConnection | None]:
            with d.engine.begin() as conn:
                target = _authorized_target(conn, p, project_id, body, project_for)
            if target[2] is not None:
                # One account must not be able to drive a provider's rate limit or bill through this route: the call
                # below is a provider round trip, and it spends the account's provider bucket (IMP-46). Spent here, in
                # the thread that runs this function, because the limiter is a synchronous call.
                limiter.check("provider_call", str(p.account_id))
            return target

        # The database work runs off the event loop, and the catalogue is awaited on it: the handler is async because the
        # catalogue is a provider round trip, not because the reads and writes are.
        _, _, connection = await asyncio.to_thread(read_target)
        # The catalogue is read with no transaction open and before the account row is locked. Sign-in takes that row
        # FOR UPDATE (identity.service.sign_in), so a slow provider inside the lock would hold every login for this
        # account behind it, and a transaction left open across the call is terminated by PostgreSQL once it has been
        # idle past the deployment's bound. A replayed request repeats the lookup: that costs a provider call, never a
        # wrong scan.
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
            with d.engine.begin() as conn:
                # The checks that authorize the write run again here, in the transaction that writes: the ones above
                # ran in a transaction that ended before the provider was asked, so the project, the asset and the
                # connection are confirmed against the state the insert actually sees, as the intake route does.
                proj, asset, _ = _authorized_target(conn, p, project_id, body, project_for)
                service.lock_account(conn, p.account_id)  # before the key is read: two retries must not both miss it
                done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="scan.create",
                                         key=idempotency_key, project_id=proj.id, payload={
                                             "asset_id": str(asset.asset_id),
                                             "model_connection_id": body.model_connection_id,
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
        200: {"description": "The stored report, exactly as it was published (ADR-050), as the bytes that were stored.",
              "content": {"application/json": {
                  "schema": {"$ref": "#/components/schemas/TracexReport"}}},
              "headers": {
                  DIGEST_HEADER: {
                      "description": "The sha-256 of the bytes in this response body, as `sha-256:<hex>`. It "
                                     "describes what was served, which is the stored body unless "
                                     f"`{REGENERATED_HEADER}: true` says the body was rebuilt.",
                      "schema": {"type": "string", "example": "sha-256:" + "0" * 64}},
                  REGENERATED_HEADER: {
                      "description": "Present with the value `true` only when the body was rebuilt because a legacy "
                                     "code block's redaction could not be verified. Absent when the body is the "
                                     "stored body; never `false`.",
                      "schema": {"type": "string", "example": "true"}},
              }},
    })
    def get_report(project_id: str, scan_id: str, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> Any:
        proj = project_for(conn, p, project_id)
        scan = service.find_scan(conn, proj.id, scan_id)
        # The stored body is served as it was stored: the route does not parse it and does not let a second
        # serialiser write it, so the bytes a client receives are the bytes the digest covers (ERR-22). The digest is
        # taken over the bytes served, which are the stored bytes unless a legacy snippet forced a rebuild; in that
        # case the stored publication digest describes bytes nobody receives, so the header carries the digest of the
        # rebuilt body and says the body was regenerated.
        body, stored_digest = reports.load_report(conn, proj.id, scan.run_id, scan.state,
                                                  audit_denied=d.audit_denied, actor_id=p.account_id,
                                                  target=str(scan.review_id))
        served = body.encode("utf-8")
        digest = hashlib.sha256(served).hexdigest()
        headers = {DIGEST_HEADER: f"sha-256:{digest}"}
        if digest != stored_digest:
            headers[REGENERATED_HEADER] = "true"
        return Response(content=served, media_type="application/json", headers=headers)
