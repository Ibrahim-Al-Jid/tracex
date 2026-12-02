# REFERENCE SPIKE, not finished R1 work: deliberately minimal; R1 replaces or extends it. See docs/foundation/r1-boundary.md
"""Scan routes: create with an Idempotency-Key, list, status, cancel, findings, evidence, report."""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any

from fastapi import Depends, FastAPI, Header, Query, Response
from pydantic import BaseModel
from sqlalchemy import Connection, text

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
from tracex.security import audit
from tracex.security.authorization import Principal

log = logging.getLogger("tracex.api")
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class ScanIn(BaseModel):
    asset_id: str


def scan_view(conn: Connection, project_id: Any, scan_id: str) -> Any:
    sid = parse_id(scan_id)
    row = conn.execute(
        text("SELECT r.id AS review_id, rr.id AS run_id, rr.state, rr.ended_at FROM reviews r JOIN review_runs rr "
             "ON rr.review_id=r.id AND rr.project_id=r.project_id WHERE r.id=:s AND r.project_id=:p "
             "ORDER BY rr.attempt DESC LIMIT 1"), {"s": sid, "p": project_id}).first() if sid else None
    if row is None:
        raise NotFound()
    return row


def register(app: FastAPI, d: Deps) -> None:
    limits, now, limiter, project_for, principal_dep, conn_dep = d.limits, d.now, d.limiter, d.project_for, d.principal_dep, d.conn_dep

    @app.post("/v1/projects/{project_id}/scans")
    def create_scan(project_id: str, body: ScanIn, response: Response, p: Principal = Depends(principal_dep),
                    conn: Connection = Depends(conn_dep),
                    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")) -> dict[str, Any]:
        proj = project_for(conn, p, project_id)
        if not idempotency_key or not (8 <= len(idempotency_key) <= 128):
            raise Unprocessable("Idempotency-Key header (8 to 128 characters) is required.")
        asset = asset_owned(conn, proj.id, body.asset_id)
        # Serialise scan creation per account so the active-scan limit and idempotency hold under concurrency.
        conn.execute(text("SELECT id FROM accounts WHERE id=:a FOR UPDATE"), {"a": p.account_id})
        digest = hashlib.sha256(json.dumps({"asset": str(asset.id)}, sort_keys=True).encode()).hexdigest()
        existing = conn.execute(
            text("SELECT id, request_digest FROM reviews WHERE project_id=:p AND requested_by=:a AND idempotency_key=:k"),
            {"p": proj.id, "a": p.account_id, "k": idempotency_key}).first()
        if existing is not None:
            if existing.request_digest != digest:
                raise Conflict("Idempotency-Key was already used with a different request.")
            response.status_code = 200
            return {"scan_id": str(existing.id), "replayed": True}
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
            {"p": proj.id, "d": digest, "k": idempotency_key, "a": p.account_id}).scalar()
        if rid is None:  # lost a race with an identical concurrent request
            raise Conflict("A request with this Idempotency-Key is in progress.")
        run = conn.execute(text("INSERT INTO review_runs(project_id,review_id) VALUES (:p,:r) RETURNING id"),
                           {"p": proj.id, "r": rid}).scalar_one()
        conn.execute(
            text("INSERT INTO run_manifests(project_id,run_id,schema_version,classifier_version,versions,budgets,config_digest) "
                 "VALUES (:p,:r,1,'foundation-0',CAST(:v AS jsonb),CAST(:b AS jsonb),:d)"),
            {"p": proj.id, "r": run, "v": json.dumps({"limits": limits.version}), "b": json.dumps(limits.model_dump(by_alias=True)),
             "d": hashlib.sha256(limits.model_dump_json().encode()).hexdigest()})
        conn.execute(text("INSERT INTO run_scopes(project_id,run_id,asset_id) VALUES (:p,:r,:a)"),
                     {"p": proj.id, "r": run, "a": asset.id})
        conn.execute(text("INSERT INTO jobs(project_id,run_id,idempotency_key) VALUES (:p,:r,:k)"),
                     {"p": proj.id, "r": run, "k": f"run:{run}"})
        audit.record(conn, event_type="scan.create", outcome="allowed", actor_id=p.account_id, project_id=proj.id, target_id=str(rid))
        response.status_code = 202
        return {"scan_id": str(rid), "replayed": False}

    @app.get("/v1/projects/{project_id}/scans")
    def list_scans(project_id: str, limit: int | None = Query(default=None, ge=1), cursor: str | None = None,
                   p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> dict[str, Any]:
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
        return {"items": [{"scan_id": str(r.review_id), "state": r.state,
                           "ended_at": r.ended_at.isoformat() if r.ended_at else None} for r in page.rows],
                "next_cursor": page.next_cursor}

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/status")
    def get_scan_status(project_id: str, scan_id: str, p: Principal = Depends(principal_dep),
                        conn: Connection = Depends(conn_dep)) -> dict[str, Any]:
        proj = project_for(conn, p, project_id)
        v = scan_view(conn, proj.id, scan_id)
        stages = conn.execute(text("SELECT stage_id,state FROM stage_runs WHERE project_id=:p AND run_id=:r "
                                   "ORDER BY created_at,id"), {"p": proj.id, "r": v.run_id}).all()
        # Public activity projection: states only, no internal identifiers or raw output.
        return {"scan_id": str(v.review_id), "state": v.state, "stages": [{"stage": s.stage_id, "state": s.state} for s in stages]}

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/evidence/{evidence_id}")
    def get_evidence(project_id: str, scan_id: str, evidence_id: str, p: Principal = Depends(principal_dep),
                     conn: Connection = Depends(conn_dep)) -> dict[str, Any]:
        proj = project_for(conn, p, project_id)
        v = scan_view(conn, proj.id, scan_id)
        eid = parse_id(evidence_id)
        row = conn.execute(text("SELECT id,locator,content_digest,source_kind FROM evidence WHERE project_id=:p AND run_id=:r AND id=:e"),
                           {"p": proj.id, "r": v.run_id, "e": eid}).first() if eid else None
        if row is None:
            raise NotFound()
        # Locators and digests only; source snippets are never stored or returned.
        return {"id": str(row.id), "locator": row.locator, "content_digest": row.content_digest, "source_kind": row.source_kind}

    @app.get("/v1/projects/{project_id}/scans/{scan_id}")
    def get_scan(project_id: str, scan_id: str, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> dict[str, Any]:
        proj = project_for(conn, p, project_id)
        v = scan_view(conn, proj.id, scan_id)
        return {"scan_id": str(v.review_id), "state": v.state, "ended_at": v.ended_at.isoformat() if v.ended_at else None}

    @app.post("/v1/projects/{project_id}/scans/{scan_id}/cancel", status_code=202)
    def cancel_scan(project_id: str, scan_id: str, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> dict[str, str]:
        proj = project_for(conn, p, project_id)
        v = scan_view(conn, proj.id, scan_id)
        locked = conn.execute(text("SELECT state FROM review_runs WHERE id=:r FOR UPDATE"), {"r": v.run_id}).scalar_one()
        if locked in ("completed", "partial", "failed", "cancelled"):
            raise Conflict("The scan already finished.")
        conn.execute(text("UPDATE review_runs SET state='cancelled', ended_at=:n, updated_at=:n WHERE id=:r"), {"n": now(), "r": v.run_id})
        audit.record(conn, event_type="scan.cancel", outcome="allowed", actor_id=p.account_id, project_id=proj.id, target_id=str(v.review_id))
        return {"state": "cancelled"}

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/report")
    def get_report(project_id: str, scan_id: str, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> Any:
        proj = project_for(conn, p, project_id)
        v = scan_view(conn, proj.id, scan_id)
        ref = conn.execute(text("SELECT payload_ref FROM reports WHERE run_id=:r AND project_id=:p"), {"r": v.run_id, "p": proj.id}).scalar()
        if ref is None:
            raise Conflict("The report is not ready.")
        return json.loads(ref[len("inline:"):])
