# REFERENCE SPIKE, not finished R1 work: deliberately minimal; R1 replaces or extends it. See docs/foundation/r1-boundary.md
"""Model connections, findings, evidence and export routes. Registered by ``create_app``."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from typing import Any

from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import Connection, text

from tracex.core.errors import Conflict, NotFound, Unprocessable
from tracex.core.ids import parse_id
from tracex.infrastructure.secrets.store import SecretStore
from tracex.security import audit
from tracex.security.authorization import Principal

PROVIDERS = {"fake": {"models": ["fake-small", "fake-large"], "capability": {"structured_output": True, "max_context": 8192}}}


class ConnectionIn(BaseModel):
    provider: str = Field(min_length=1, max_length=40)
    api_key: SecretStr = Field(min_length=8, max_length=512)  # never echoed back or logged


def register(app: FastAPI, *, principal_dep: Callable[..., Principal], conn_dep: Callable[..., Any],
             project_for: Callable[..., Any], scan_view: Callable[..., Any], secrets: SecretStore) -> None:
    def _conn(row: Any) -> dict[str, Any]:
        # No secret_ref and no key material in any response.
        return {"id": str(row.id), "provider": row.provider, "status": row.status, "capability": row.capability,
                "created_at": row.created_at.isoformat()}


    @app.post("/v1/model-connections", status_code=201)
    def create_connection(body: ConnectionIn, p: Principal = Depends(principal_dep),
                          conn: Connection = Depends(conn_dep)) -> dict[str, Any]:
        spec = PROVIDERS.get(body.provider)
        if spec is None:
            raise Unprocessable("Unsupported provider.")
        ref = secrets.put(body.api_key.get_secret_value())
        row = conn.execute(
            text("INSERT INTO model_connections(account_id,provider,secret_ref,capability,status) "
                 "VALUES (:a,:p,:s,CAST(:c AS jsonb),'pending_verification') "
                 "RETURNING id,provider,status,capability,created_at"),
            {"a": p.account_id, "p": body.provider, "s": ref, "c": json.dumps(spec["capability"])}).one()
        audit.record(conn, event_type="model_connection.create", outcome="allowed", actor_id=p.account_id, target_id=str(row.id))
        return _conn(row)

    @app.post("/v1/model-connections/{connection_id}/verify")
    def verify_connection(connection_id: str, p: Principal = Depends(principal_dep),
                          conn: Connection = Depends(conn_dep)) -> dict[str, Any]:
        """Blueprint 04: a connection is only usable after it has been verified with the provider.

        The foundation has one provider ("fake"), so verification here is a call to that fake: it records the
        state change and nothing else. A real provider check arrives with the first real adapter (R1.3).
        """
        row = _owned(conn, p, connection_id)
        if row.status == "revoked":
            raise Conflict("Connection is revoked.")
        updated = conn.execute(
            text("UPDATE model_connections SET status='ready' WHERE id=:i AND account_id=:a "
                 "RETURNING id,provider,status,capability,created_at"), {"i": row.id, "a": p.account_id}).one()
        audit.record(conn, event_type="model_connection.verify", outcome="allowed", actor_id=p.account_id,
                     target_id=str(row.id))
        return _conn(updated)

    @app.get("/v1/model-connections")
    def list_connections(p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> dict[str, Any]:
        rows = conn.execute(text("SELECT id,provider,status,capability,created_at FROM model_connections "
                                 "WHERE account_id=:a AND status<>'revoked' "
                                 "ORDER BY created_at,id"), {"a": p.account_id}).all()
        return {"items": [_conn(r) for r in rows]}

    def _owned(conn: Connection, p: Principal, connection_id: str) -> Any:
        cid = parse_id(connection_id)
        row = conn.execute(text("SELECT id,provider,status,capability,created_at,secret_ref FROM model_connections "
                                "WHERE id=:i AND account_id=:a "
                                "AND status<>'revoked'"), {"i": cid, "a": p.account_id}).first() if cid else None
        if row is None:
            raise NotFound()
        return row

    @app.get("/v1/model-connections/{connection_id}/models")
    def models(connection_id: str, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> dict[str, Any]:
        row = _owned(conn, p, connection_id)
        return {"items": PROVIDERS[row.provider]["models"]}

    @app.delete("/v1/model-connections/{connection_id}", status_code=204)
    def revoke_connection(connection_id: str, p: Principal = Depends(principal_dep),
                          conn: Connection = Depends(conn_dep)) -> JSONResponse:
        row = _owned(conn, p, connection_id)
        secrets.delete(row.secret_ref)
        conn.execute(text("UPDATE model_connections SET status='revoked', updated_at=now() WHERE id=:i"), {"i": row.id})
        audit.record(conn, event_type="model_connection.revoke", outcome="allowed", actor_id=p.account_id, target_id=str(row.id))
        return JSONResponse(status_code=204, content=None)

    def _findings(conn: Connection, project_id: Any, run_id: Any) -> list[dict[str, Any]]:
        occ = conn.execute(
            text("SELECT o.id AS occ_id, f.id AS finding_id, f.weakness_id, o.validation_state, o.observation_state, "
                 "r.severity, r.priority, r.confidence, r.score FROM finding_occurrences o "
                 "JOIN findings f ON f.project_id=o.project_id AND f.id=o.finding_id "
                 "LEFT JOIN risk_assessments r ON r.project_id=o.project_id AND r.occurrence_id=o.id "
                 "WHERE o.project_id=:p AND o.run_id=:r ORDER BY f.weakness_id, f.id"),
            {"p": project_id, "r": run_id}).all()
        out = []
        for o in occ:
            ev = conn.execute(
                text("SELECT e.id, e.locator, e.content_digest, e.source_kind FROM finding_evidence fe "
                     "JOIN evidence e ON e.project_id=fe.project_id AND e.run_id=fe.run_id AND e.id=fe.evidence_id "
                     "WHERE fe.project_id=:p AND fe.occurrence_id=:o ORDER BY e.id"), {"p": project_id, "o": o.occ_id}).all()
            out.append({
                "finding_id": str(o.finding_id), "occurrence_id": str(o.occ_id), "weakness_id": o.weakness_id,
                "validation_state": o.validation_state, "observation_state": o.observation_state,
                "severity": o.severity or "unassessed", "priority": o.priority or "triage",
                "confidence": o.confidence, "score": float(o.score) if o.score is not None else None,
                # Locators and digests only. Source snippets are never stored or returned.
                "evidence": [{"id": str(e.id), "locator": e.locator, "content_digest": e.content_digest,
                              "source_kind": e.source_kind} for e in ev],
            })
        return out

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/findings")
    def list_findings(project_id: str, scan_id: str, p: Principal = Depends(principal_dep),
                      conn: Connection = Depends(conn_dep)) -> dict[str, Any]:
        proj = project_for(conn, p, project_id)
        v = scan_view(conn, proj.id, scan_id)
        return {"items": _findings(conn, proj.id, v.run_id), "scan_state": v.state}

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/findings/{finding_id}")
    def get_finding(project_id: str, scan_id: str, finding_id: str, p: Principal = Depends(principal_dep),
                    conn: Connection = Depends(conn_dep)) -> dict[str, Any]:
        proj = project_for(conn, p, project_id)
        v = scan_view(conn, proj.id, scan_id)
        for f in _findings(conn, proj.id, v.run_id):
            if f["finding_id"] == str(parse_id(finding_id) or uuid.UUID(int=0)):
                return f
        raise NotFound()

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/export")
    def export_json(project_id: str, scan_id: str, p: Principal = Depends(principal_dep),
                    conn: Connection = Depends(conn_dep)) -> JSONResponse:
        proj = project_for(conn, p, project_id)
        v = scan_view(conn, proj.id, scan_id)
        if v.state not in ("completed", "partial"):
            raise Conflict("The scan has no exportable result.")
        cov = conn.execute(text("SELECT check_id,state,reason,eligible_count,reviewed_count FROM coverage_records "
                                "WHERE project_id=:p AND run_id=:r ORDER BY check_id"), {"p": proj.id, "r": v.run_id}).all()
        audit.record(conn, event_type="scan.export", outcome="allowed", actor_id=p.account_id, project_id=proj.id,
                     target_id=str(v.review_id))
        body = {"format": "tracex-export-1", "scan_id": str(v.review_id), "state": v.state,
                "findings": _findings(conn, proj.id, v.run_id),
                "coverage": [{"check_id": c.check_id, "state": c.state, "reason": c.reason,
                              "eligible_count": c.eligible_count, "reviewed_count": c.reviewed_count} for c in cov]}
        return JSONResponse(content=body, headers={"Content-Disposition": f'attachment; filename="tracex-{v.review_id}.json"'})
