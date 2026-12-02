# REFERENCE SPIKE, not finished R1 work: deliberately minimal; R1 replaces or extends it. See docs/foundation/r1-boundary.md
"""Model connections, findings, evidence and export routes. Registered by ``create_app``."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from typing import Any, Literal

from fastapi import Depends, FastAPI, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import Connection, text

from tracex.api import idempotency
from tracex.core.errors import Conflict, NotFound, Unprocessable
from tracex.core.ids import parse_id
from tracex.core.limits import Limits
from tracex.core.pagination import decode_cursor, page_size, paginate, ts_key
from tracex.infrastructure.secrets.store import SecretStore
from tracex.modules.reviews.report import build_export, load_report
from tracex.modules.risk.overrides import OverrideError, set_override
from tracex.security import audit
from tracex.security.authorization import Principal

PROVIDERS = {"fake": {"models": ["fake-small", "fake-large"], "capability": {"structured_output": True, "max_context": 8192}}}


class ConnectionIn(BaseModel):
    provider: str = Field(min_length=1, max_length=40)
    api_key: SecretStr = Field(min_length=8, max_length=512)  # never echoed back or logged


class OverrideIn(BaseModel):
    priority: Literal["P0", "P1", "P2", "P3", "excluded"] | None  # null removes the override
    reason: str = Field(min_length=3, max_length=500)


class RotateIn(BaseModel):
    api_key: SecretStr = Field(min_length=8, max_length=512)  # replaces the stored key; never echoed back


def register(app: FastAPI, *, principal_dep: Callable[..., Principal], conn_dep: Callable[..., Any],
             project_for: Callable[..., Any], scan_view: Callable[..., Any], secrets: SecretStore, limits: Limits,
             cursor_secret: bytes, secret: bytes, audit_denied: Callable[..., None]) -> None:
    def _conn(row: Any) -> dict[str, Any]:
        # No secret_ref and no key material in any response.
        return {"id": str(row.id), "provider": row.provider, "status": row.status, "capability": row.capability,
                "created_at": row.created_at.isoformat()}


    @app.post("/v1/model-connections", status_code=201)
    def create_connection(body: ConnectionIn, idempotency_key: idempotency.IdempotencyKey,
                          p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> Any:
        spec = PROVIDERS.get(body.provider)
        if spec is None:
            raise Unprocessable("Unsupported provider.")
        done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="model_connection.create",
                                 key=idempotency_key,
                                 payload={"provider": body.provider, "api_key": body.api_key.get_secret_value()})
        if (stored := done.stored()) is not None:
            return done.replay(stored)
        ref = secrets.put(body.api_key.get_secret_value())
        row = conn.execute(
            text("INSERT INTO model_connections(account_id,provider,secret_ref,capability,status) "
                 "VALUES (:a,:p,:s,CAST(:c AS jsonb),'pending_verification') "
                 "RETURNING id,provider,status,capability,created_at"),
            {"a": p.account_id, "p": body.provider, "s": ref, "c": json.dumps(spec["capability"])}).one()
        audit.record(conn, event_type="model_connection.create", outcome="allowed", actor_id=p.account_id, target_id=str(row.id))
        view = _conn(row)
        done.record(status_code=201, body=view)
        return view

    @app.post("/v1/model-connections/{connection_id}/rotate")
    def rotate_connection(connection_id: str, body: RotateIn, idempotency_key: idempotency.IdempotencyKey,
                          p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> Any:
        """Replace the stored key. The connection goes back to pending_verification and must be verified again."""
        row = _owned(conn, p, connection_id)
        done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="model_connection.rotate",
                                 key=idempotency_key,
                                 payload={"connection_id": str(row.id), "api_key": body.api_key.get_secret_value()})
        if (stored := done.stored()) is not None:
            return done.replay(stored)
        new_ref = secrets.put(body.api_key.get_secret_value())
        secrets.delete(row.secret_ref)
        updated = conn.execute(
            text("UPDATE model_connections SET secret_ref=:s, status='pending_verification', updated_at=now() "
                 "WHERE id=:i AND account_id=:a RETURNING id,provider,status,capability,created_at"),
            {"s": new_ref, "i": row.id, "a": p.account_id}).one()
        audit.record(conn, event_type="model_connection.rotate", outcome="allowed", actor_id=p.account_id,
                     target_id=str(row.id))
        view = _conn(updated)
        done.record(status_code=200, body=view)
        return view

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
    def list_connections(p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep),
                         limit: int | None = Query(default=None, ge=1), cursor: str | None = None) -> dict[str, Any]:
        size = page_size(limits, limit)
        scope = f"model-connections:{p.account_id}"
        after = decode_cursor(cursor_secret, scope, cursor, 2) if cursor else None
        rows = conn.execute(
            text("SELECT id,provider,status,capability,created_at FROM model_connections "
                 "WHERE account_id=:a AND status<>'revoked' "
                 "AND (CAST(:ts AS timestamptz) IS NULL OR (created_at, id) > (CAST(:ts AS timestamptz), CAST(:id AS uuid))) "
                 "ORDER BY created_at,id LIMIT :l"),
            {"a": p.account_id, "l": size + 1, "ts": after[0] if after else None, "id": after[1] if after else None}).all()
        page = paginate(rows, size, cursor_secret, scope, lambda r: [ts_key(r.created_at), str(r.id)])
        return {"items": [_conn(r) for r in page.rows], "next_cursor": page.next_cursor}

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
    def revoke_connection(connection_id: str, idempotency_key: idempotency.IdempotencyKey,
                          p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> Response:
        # The replay is answered before the ownership lookup: a revoked connection is no longer returned by
        # _owned, so a retry of a successful delete replays the 204 instead of 404ing.
        done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="model_connection.delete",
                                 key=idempotency_key,
                                 payload={"connection_id": str(parse_id(connection_id) or connection_id)})
        if (stored := done.stored()) is not None:
            return done.replay(stored)
        row = _owned(conn, p, connection_id)
        secrets.delete(row.secret_ref)
        conn.execute(text("UPDATE model_connections SET status='revoked', updated_at=now() WHERE id=:i"), {"i": row.id})
        audit.record(conn, event_type="model_connection.revoke", outcome="allowed", actor_id=p.account_id, target_id=str(row.id))
        done.record(status_code=204)
        return JSONResponse(status_code=204, content=None)

    def _findings(conn: Connection, project_id: Any, run_id: Any, *, after: list[str] | None = None,
                  fetch: int | None = None) -> list[dict[str, Any]]:
        """Findings of one run in (weakness, finding, occurrence) order; ``after`` and ``fetch`` page it (keyset)."""
        occ = conn.execute(
            text("SELECT o.id AS occ_id, f.id AS finding_id, f.weakness_id, o.validation_state, o.observation_state, "
                 "r.severity, r.priority, r.confidence, r.score FROM finding_occurrences o "
                 "JOIN findings f ON f.project_id=o.project_id AND f.id=o.finding_id "
                 "LEFT JOIN risk_assessments r ON r.project_id=o.project_id AND r.occurrence_id=o.id "
                 "WHERE o.project_id=:p AND o.run_id=:r "
                 "AND (CAST(:w AS text) IS NULL OR (f.weakness_id, f.id, o.id) > (CAST(:w AS text), CAST(:f AS uuid), CAST(:o AS uuid))) "
                 "ORDER BY f.weakness_id, f.id, o.id LIMIT CAST(:l AS bigint)"),
            {"p": project_id, "r": run_id, "l": fetch, "w": after[0] if after else None,
             "f": after[1] if after else None, "o": after[2] if after else None}).all()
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
                      conn: Connection = Depends(conn_dep), limit: int | None = Query(default=None, ge=1),
                      cursor: str | None = None) -> dict[str, Any]:
        proj = project_for(conn, p, project_id)
        v = scan_view(conn, proj.id, scan_id)
        size = page_size(limits, limit)
        scope = f"findings:{proj.id}:{v.run_id}"
        after = decode_cursor(cursor_secret, scope, cursor, 3) if cursor else None
        rows = _findings(conn, proj.id, v.run_id, after=after, fetch=size + 1)
        page = paginate(rows, size, cursor_secret, scope,
                        lambda f: [f["weakness_id"], f["finding_id"], f["occurrence_id"]])
        return {"items": page.rows, "next_cursor": page.next_cursor, "scan_state": v.state}

    @app.put("/v1/projects/{project_id}/findings/{finding_id}/override")
    def override_finding(project_id: str, finding_id: str, body: OverrideIn, idempotency_key: idempotency.IdempotencyKey,
                         p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> Any:
        """The project owner sets, changes or removes the priority of one finding, with a reason (risk-policy-2).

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

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/evidence")
    def list_evidence(project_id: str, scan_id: str, p: Principal = Depends(principal_dep),
                      conn: Connection = Depends(conn_dep), limit: int | None = Query(default=None, ge=1),
                      cursor: str | None = None) -> dict[str, Any]:
        proj = project_for(conn, p, project_id)
        v = scan_view(conn, proj.id, scan_id)
        size = page_size(limits, limit)
        scope = f"evidence:{proj.id}:{v.run_id}"
        after = decode_cursor(cursor_secret, scope, cursor, 2) if cursor else None
        rows = conn.execute(
            text("SELECT id,locator,content_digest,source_kind,created_at FROM evidence WHERE project_id=:p AND run_id=:r "
                 "AND (CAST(:ts AS timestamptz) IS NULL OR (created_at, id) > (CAST(:ts AS timestamptz), CAST(:id AS uuid))) "
                 "ORDER BY created_at,id LIMIT :l"),
            {"p": proj.id, "r": v.run_id, "l": size + 1, "ts": after[0] if after else None,
             "id": after[1] if after else None}).all()
        page = paginate(rows, size, cursor_secret, scope, lambda r: [ts_key(r.created_at), str(r.id)])
        # Locators and digests only; source snippets are never stored or returned.
        return {"items": [{"id": str(e.id), "locator": e.locator, "content_digest": e.content_digest,
                           "source_kind": e.source_kind} for e in page.rows], "next_cursor": page.next_cursor}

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
        # Built from the stored report only: no findings or coverage table is read here.
        body, digest = load_report(conn, proj.id, v.run_id, v.state, audit_denied=audit_denied,
                                   actor_id=p.account_id, target=str(v.review_id))
        audit.record(conn, event_type="scan.export", outcome="allowed", actor_id=p.account_id, project_id=proj.id,
                     target_id=str(v.review_id))
        return JSONResponse(content=build_export(body, digest),
                            headers={"Content-Disposition": f'attachment; filename="tracex-{v.review_id}.json"'})
