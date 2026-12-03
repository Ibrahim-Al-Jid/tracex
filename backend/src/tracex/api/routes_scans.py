# REFERENCE SPIKE, not finished R1 work: deliberately minimal; R1 replaces or extends it. See docs/foundation/r1-boundary.md
"""Scan routes: create with an Idempotency-Key, list, status, cancel, findings, evidence, report."""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fastapi import Depends, FastAPI, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import Connection, text

from tracex.api import idempotency
from tracex.api.deps import Deps
from tracex.api.routes_uploads import asset_owned
from tracex.core.errors import (
    Conflict,
    NotFound,
    QuotaExceeded,
    Unprocessable,
)
from tracex.core.ids import parse_id
from tracex.core.pagination import decode_cursor, page_size, paginate, ts_key
from tracex.modules.reviews import stages
from tracex.modules.reviews import status as pub
from tracex.modules.reviews.report import ReportIntegrity, load_report
from tracex.security import audit
from tracex.security.authorization import Principal

log = logging.getLogger("tracex.api")
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class ScanIn(BaseModel):
    asset_id: str


class StageOut(BaseModel):
    stage: str
    label: str
    state: str  # queued | running | completed | skipped | failed | cancelled
    message: str | None
    reason_code: str | None
    started_at: str | None
    ended_at: str | None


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


class CoverageOut(BaseModel):
    counts: dict[str, int]
    records: list[CoverageRecordOut]


class ScanOut(BaseModel):
    scan_id: str
    state: str  # queued | running | completed | partial | failed | cancelled
    message: str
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


@dataclass(frozen=True)
class ScanRow:
    """One scan as the API sees it. ``state`` is already the public state; ``raw_state`` never leaves the server."""

    review_id: Any
    run_id: Any
    state: str
    raw_state: str
    started_at: datetime | None
    ended_at: datetime | None


def scan_view(conn: Connection, project_id: Any, scan_id: str) -> ScanRow:
    sid = parse_id(scan_id)
    row = conn.execute(
        text("SELECT r.id AS review_id, rr.id AS run_id, rr.state, rr.started_at, rr.ended_at FROM reviews r JOIN review_runs rr "
             "ON rr.review_id=r.id AND rr.project_id=r.project_id WHERE r.id=:s AND r.project_id=:p "
             "ORDER BY rr.attempt DESC LIMIT 1"), {"s": sid, "p": project_id}).first() if sid else None
    if row is None:
        raise NotFound()
    return ScanRow(row.review_id, row.run_id, pub.public_run_state(row.state), row.state, row.started_at, row.ended_at)


def _iso(v: datetime | None) -> str | None:
    return v.isoformat() if v else None


def register(app: FastAPI, d: Deps) -> None:
    limits, now, limiter, project_for, principal_dep, conn_dep = d.limits, d.now, d.limiter, d.project_for, d.principal_dep, d.conn_dep
    secret = d.secret

    @app.post("/v1/projects/{project_id}/scans", status_code=202, response_model=ScanCreatedOut)
    def create_scan(project_id: str, body: ScanIn, idempotency_key: idempotency.IdempotencyKey,
                    p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> Any:
        proj = project_for(conn, p, project_id)
        key = idempotency_key
        asset = asset_owned(conn, proj.id, body.asset_id)
        # Serialise scan creation per account so the active-scan limit and idempotency hold under concurrency.
        conn.execute(text("SELECT id FROM accounts WHERE id=:a FOR UPDATE"), {"a": p.account_id})
        done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="scan.create",
                                 key=key, project_id=proj.id, payload={"asset_id": str(asset.id)})
        if (stored := done.stored()) is not None:
            return done.replay(stored)
        digest = done.digest
        limiter.check("scan", str(p.account_id))
        active = conn.execute(
            text("SELECT count(*) FROM review_runs rr JOIN reviews r ON r.id=rr.review_id AND r.project_id=rr.project_id "
                 "JOIN projects pr ON pr.id=r.project_id WHERE pr.account_id=:a AND rr.state NOT IN "
                 "('completed','partial','failed','cancelled')"), {"a": p.account_id}).scalar_one()
        if active >= limits.active_reviews_per_account:
            raise QuotaExceeded("Too many active scans.")
        has_artifact = conn.execute(
            text("SELECT 1 FROM artifacts a JOIN artifact_versions av ON av.artifact_id=a.id AND av.project_id=a.project_id "
                 "WHERE a.asset_id=:a AND a.project_id=:p LIMIT 1"), {"a": asset.id, "p": proj.id}).first()
        if has_artifact is None:
            raise Unprocessable("The asset has no uploaded artifact.")
        rid = conn.execute(
            text("INSERT INTO reviews(project_id,request_digest,idempotency_key,requested_by) VALUES (:p,:d,:k,:a) "
                 "ON CONFLICT (project_id,requested_by,idempotency_key) DO NOTHING RETURNING id"),
            {"p": proj.id, "d": digest, "k": key, "a": p.account_id}).scalar()
        if rid is None:  # defensive: the advisory lock above already serialises this key
            raise Conflict("A request with this Idempotency-Key is in progress.")
        run = conn.execute(text("INSERT INTO review_runs(project_id,review_id) VALUES (:p,:r) RETURNING id"),
                           {"p": proj.id, "r": rid}).scalar_one()
        # The manifest records the configuration this request applied: the limits digest here, and the rule-pack and
        # tool-version digest of each tool run in tool_runs.config_digest (blueprint 03). No endpoint reads the manifest
        # yet; the read arrives with the stage that exposes it.
        conn.execute(
            text("INSERT INTO run_manifests(project_id,run_id,schema_version,classifier_version,versions,budgets,config_digest) "
                 "VALUES (:p,:r,1,'foundation-0',CAST(:v AS jsonb),CAST(:b AS jsonb),:d)"),
            {"p": proj.id, "r": run, "v": json.dumps({"limits": limits.version}), "b": json.dumps(limits.model_dump(by_alias=True)),
             "d": hashlib.sha256(limits.model_dump_json().encode()).hexdigest()})
        conn.execute(text("INSERT INTO run_scopes(project_id,run_id,asset_id) VALUES (:p,:r,:a)"),
                     {"p": proj.id, "r": run, "a": asset.id})
        stages.queue(conn, proj.id, run)  # every stage is visible as queued from the moment the scan exists
        conn.execute(text("INSERT INTO jobs(project_id,run_id,idempotency_key) VALUES (:p,:r,:k)"),
                     {"p": proj.id, "r": run, "k": f"run:{run}"})
        audit.record(conn, event_type="scan.create", outcome="allowed", actor_id=p.account_id, project_id=proj.id, target_id=str(rid))
        view = ScanCreatedOut(scan_id=str(rid))
        done.record(status_code=202, body=view.model_dump())
        return view

    @app.get("/v1/projects/{project_id}/scans", response_model=ScanListOut)
    def list_scans(project_id: str, limit: int | None = Query(default=None, ge=1), cursor: str | None = None,
                   p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> ScanListOut:
        proj = project_for(conn, p, project_id)
        size = page_size(limits, limit)
        scope = f"scans:{proj.id}"
        after = decode_cursor(d.secret, scope, cursor, 2) if cursor else None
        rows = conn.execute(
            text("SELECT r.id AS review_id, r.created_at, rr.state, rr.ended_at FROM reviews r "
                 "JOIN LATERAL (SELECT state, ended_at FROM review_runs x WHERE x.review_id=r.id AND x.project_id=r.project_id "
                 "ORDER BY x.attempt DESC LIMIT 1) rr ON true WHERE r.project_id=:p "
                 "AND (CAST(:ts AS timestamptz) IS NULL OR (r.created_at, r.id) > (CAST(:ts AS timestamptz), CAST(:id AS uuid))) "
                 "ORDER BY r.created_at, r.id LIMIT :l"),
            {"p": proj.id, "l": size + 1, "ts": after[0] if after else None, "id": after[1] if after else None}).all()
        page = paginate(rows, size, d.secret, scope, lambda r: [ts_key(r.created_at), str(r.review_id)])
        return ScanListOut(
            items=[ScanOut(scan_id=str(r.review_id), state=pub.public_run_state(r.state),
                           message=pub.run_message(r.state), ended_at=_iso(r.ended_at)) for r in page.rows],
            next_cursor=page.next_cursor)

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/status", response_model=StatusOut)
    def get_scan_status(project_id: str, scan_id: str, p: Principal = Depends(principal_dep),
                        conn: Connection = Depends(conn_dep)) -> StatusOut:
        proj = project_for(conn, p, project_id)
        v = scan_view(conn, proj.id, scan_id)
        rows = stages.rows(conn, proj.id, v.run_id)
        views = [pub.stage_view(r) for r in rows]
        # Coverage comes from the same digest-checked body the report and export routes serve, never from live tables,
        # so status can never show numbers no other route would serve. load_report records the integrity denial.
        cov = None
        # report_available means "a report exists", not "a report could be served here". A row that is stored out of
        # line or fails its digest is still present, and answering false would tell a client the scan produced no
        # report while /report answers report_integrity for the same run: two different answers to the same question.
        report_available = conn.execute(text("SELECT 1 FROM reports WHERE run_id=:r AND project_id=:p"),
                                        {"r": v.run_id, "p": proj.id}).first() is not None
        try:
            body, _digest = load_report(conn, proj.id, v.run_id, v.state, audit_denied=d.audit_denied,
                                        actor_id=p.account_id, target=str(v.review_id))
        except (Conflict, ReportIntegrity):
            pass
        else:
            cov = json.loads(body).get("coverage")
        # Public activity projection: fixed vocabulary and allowlisted messages, no internal identifiers or raw output.
        failure = pub.failure_view(views) if v.state == "failed" else None
        return StatusOut(
            scan_id=str(v.review_id), state=v.state, message=pub.run_message(v.state),
            partial=v.state == "partial", started_at=_iso(v.started_at), ended_at=_iso(v.ended_at),
            failure=FailureOut(**failure) if failure is not None else None,
            stages=[StageOut(**s) for s in views],
            coverage=CoverageOut.model_validate(cov) if cov is not None else None,
            report_available=report_available)

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/evidence/{evidence_id}", response_model=EvidenceOut)
    def get_evidence(project_id: str, scan_id: str, evidence_id: str, p: Principal = Depends(principal_dep),
                     conn: Connection = Depends(conn_dep)) -> EvidenceOut:
        proj = project_for(conn, p, project_id)
        v = scan_view(conn, proj.id, scan_id)
        eid = parse_id(evidence_id)
        row = conn.execute(text("SELECT id,locator,content_digest,source_kind FROM evidence WHERE project_id=:p AND run_id=:r AND id=:e"),
                           {"p": proj.id, "r": v.run_id, "e": eid}).first() if eid else None
        if row is None:
            raise NotFound()
        # Locators and digests only; source snippets are never stored or returned.
        return EvidenceOut(id=str(row.id), locator=row.locator, content_digest=row.content_digest, source_kind=row.source_kind)

    @app.get("/v1/projects/{project_id}/scans/{scan_id}", response_model=ScanOut)
    def get_scan(project_id: str, scan_id: str, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> ScanOut:
        proj = project_for(conn, p, project_id)
        v = scan_view(conn, proj.id, scan_id)
        return ScanOut(scan_id=str(v.review_id), state=v.state, message=pub.run_message(v.state), ended_at=_iso(v.ended_at))

    @app.post("/v1/projects/{project_id}/scans/{scan_id}/cancel", status_code=202, response_model=ScanCancelledOut)
    def cancel_scan(project_id: str, scan_id: str, idempotency_key: idempotency.IdempotencyKey,
                    p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> Any:
        proj = project_for(conn, p, project_id)
        v = scan_view(conn, proj.id, scan_id)
        done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="scan.cancel",
                                 key=idempotency_key, project_id=proj.id, payload={"scan_id": str(v.review_id)})
        if (stored := done.stored()) is not None:
            return done.replay(stored)
        locked = conn.execute(text("SELECT state FROM review_runs WHERE id=:r FOR UPDATE"), {"r": v.run_id}).scalar_one()
        if locked in ("completed", "partial", "failed", "cancelled"):
            raise Conflict("The scan already finished.")
        conn.execute(text("UPDATE review_runs SET state='cancelled', ended_at=:n, updated_at=:n WHERE id=:r"), {"n": now(), "r": v.run_id})
        # The stages say the same thing as the run: nothing that has not finished is left queued or running.
        stages.cancel_open(conn, proj.id, v.run_id, now())
        audit.record(conn, event_type="scan.cancel", outcome="allowed", actor_id=p.account_id, project_id=proj.id, target_id=str(v.review_id))
        view = ScanCancelledOut(state="cancelled")
        done.record(status_code=202, body=view.model_dump())
        return view

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/report")
    def get_report(project_id: str, scan_id: str, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> Any:
        proj = project_for(conn, p, project_id)
        v = scan_view(conn, proj.id, scan_id)
        body, _digest = load_report(conn, proj.id, v.run_id, v.state, audit_denied=d.audit_denied,
                                    actor_id=p.account_id, target=str(v.review_id))
        return JSONResponse(content=json.loads(body))
