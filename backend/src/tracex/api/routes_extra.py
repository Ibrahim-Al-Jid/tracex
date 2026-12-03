# REFERENCE SPIKE, not finished R1 work: deliberately minimal; R1 replaces or extends it. See docs/foundation/r1-boundary.md
"""Model connections, findings, evidence and export routes. Registered by ``create_app``."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any, Literal

from fastapi import Depends, FastAPI, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import Connection, Engine, bindparam, text

from tracex.api import idempotency
from tracex.core.errors import NotFound, Unavailable, Unprocessable
from tracex.core.ids import parse_id
from tracex.core.limits import Limits
from tracex.core.pagination import decode_cursor, page_size, paginate, ts_key
from tracex.infrastructure.secrets.store import SecretStore, SecretStoreUnavailable
from tracex.intelligence.models.contracts import VerificationResult, verification_message
from tracex.intelligence.models.gateway import ModelGateway
from tracex.modules.model_connections.verification import ConnectionVerificationService, owned_connection
from tracex.modules.reviews.report import build_export, load_report
from tracex.modules.risk.overrides import OverrideError, set_override
from tracex.security import audit
from tracex.security.authorization import Principal

log = logging.getLogger(__name__)
PENDING_CONNECTION_CHANGES = "pending_model_connection_changes"


def finish_secret_changes(conn: Connection, secrets: SecretStore, *, committed: bool) -> None:
    for new_ref, old_ref in conn.info.pop(PENDING_CONNECTION_CHANGES, []):
        ref = old_ref if committed else new_ref
        if ref is not None:
            try:
                secrets.delete(ref)
            except Exception:
                log.warning("Model connection secret cleanup failed.")


def save_key(secrets: SecretStore, key: str) -> str:
    try:
        return secrets.put(key)
    except (OSError, SecretStoreUnavailable):
        raise Unavailable("The model key could not be stored.") from None


class ConnectionVerification(VerificationResult):
    id: uuid.UUID
    capability: dict[str, Any]
    created_at: datetime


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
             cursor_secret: bytes, secret: bytes, audit_denied: Callable[..., None], gateway: ModelGateway,
             engine: Engine, verify_principal_dep: Callable[..., Principal], check_verify_rate: Callable[[Principal], None]) -> None:
    verification = ConnectionVerificationService(engine, gateway)

    def _conn(row: Any) -> dict[str, Any]:
        # No secret_ref and no key material in any response.
        verified_at = getattr(row, "verified_at", None)
        error_code = getattr(row, "verification_error_code", None)
        return {
            "id": str(row.id), "provider": row.provider, "status": row.status, "capability": row.capability,
            "created_at": row.created_at.isoformat(), "verified_at": verified_at.isoformat() if verified_at else None,
            "error_code": error_code, "message": verification_message(row.status, error_code),
            "duration_ms": getattr(row, "verification_duration_ms", None),
        }


    @app.post("/v1/model-connections", status_code=201)
    def create_connection(body: ConnectionIn, idempotency_key: idempotency.IdempotencyKey,
                          p: Principal = Depends(verify_principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> Any:
        spec = gateway.profile(body.provider)
        if spec is None:
            raise Unprocessable("Unsupported provider.")
        done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="model_connection.create",
                                 key=idempotency_key,
                                 payload={"provider": body.provider, "api_key": body.api_key.get_secret_value()})
        if (stored := done.stored()) is not None:
            return done.replay(stored)
        ref = save_key(secrets, body.api_key.get_secret_value())
        conn.info.setdefault(PENDING_CONNECTION_CHANGES, []).append((ref, None))
        row = conn.execute(
            text("INSERT INTO model_connections(account_id,provider,secret_ref,capability,status) "
                 "VALUES (:a,:p,:s,CAST(:c AS jsonb),'pending_verification') "
                 "RETURNING id,provider,status,capability,created_at"),
            {"a": p.account_id, "p": body.provider, "s": ref, "c": json.dumps(spec.capability)}).one()
        audit.record(conn, event_type="model_connection.create", outcome="allowed", actor_id=p.account_id, target_id=str(row.id))
        view = _conn(row)
        done.record(status_code=201, body=view)
        return view

    @app.post("/v1/model-connections/{connection_id}/rotate")
    def rotate_connection(connection_id: str, body: RotateIn, idempotency_key: idempotency.IdempotencyKey,
                          p: Principal = Depends(verify_principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> Any:
        """Replace the stored key. The connection goes back to pending_verification and must be verified again."""
        # The replay is answered before the ownership lookup, for the same reason as the delete below: a
        # connection revoked after a successful rotate is no longer returned by the ownership lookup, so a
        # retry of that rotate must replay its recorded 200 instead of answering 404.
        done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="model_connection.rotate",
                                 key=idempotency_key,
                                 payload={"connection_id": str(parse_id(connection_id) or connection_id),
                                          "api_key": body.api_key.get_secret_value()})
        if (stored := done.stored()) is not None:
            return done.replay(stored)
        row = owned_connection(conn, p.account_id, connection_id, lock=True)
        new_ref = save_key(secrets, body.api_key.get_secret_value())
        conn.info.setdefault(PENDING_CONNECTION_CHANGES, []).append((new_ref, row.secret_ref))
        updated = conn.execute(
            text("UPDATE model_connections SET secret_ref=:s, status='pending_verification', updated_at=now(), "
                 "verification_attempt_id=NULL, verification_deadline=NULL, verified_at=NULL, "
                 "verification_error_code=NULL, verification_duration_ms=NULL "
                 "WHERE id=:i AND account_id=:a RETURNING id,provider,status,capability,created_at"),
            {"s": new_ref, "i": row.id, "a": p.account_id}).one()
        audit.record(conn, event_type="model_connection.rotate", outcome="allowed", actor_id=p.account_id,
                     target_id=str(row.id))
        view = _conn(updated)
        done.record(status_code=200, body=view)
        return view

    @app.post("/v1/model-connections/{connection_id}/verify", response_model=ConnectionVerification)
    async def verify_connection(connection_id: str, p: Principal = Depends(verify_principal_dep)) -> dict[str, Any]:
        await asyncio.to_thread(check_verify_rate, p)
        return _conn(await verification.verify(p.account_id, connection_id))

    @app.get("/v1/model-connections")
    def list_connections(p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep),
                         limit: int | None = Query(default=None, ge=1), cursor: str | None = None) -> dict[str, Any]:
        size = page_size(limits, limit)
        scope = f"model-connections:{p.account_id}"
        after = decode_cursor(cursor_secret, scope, cursor, 2) if cursor else None
        rows = conn.execute(
            text("SELECT id,provider,status,capability,created_at,verified_at,verification_error_code,verification_duration_ms "
                 "FROM model_connections WHERE account_id=:a AND revoked_at IS NULL "
                 "AND (CAST(:ts AS timestamptz) IS NULL OR (created_at, id) > (CAST(:ts AS timestamptz), CAST(:id AS uuid))) "
                 "ORDER BY created_at,id LIMIT :l"),
            {"a": p.account_id, "l": size + 1, "ts": after[0] if after else None, "id": after[1] if after else None}).all()
        page = paginate(rows, size, cursor_secret, scope, lambda r: [ts_key(r.created_at), str(r.id)])
        return {"items": [_conn(r) for r in page.rows], "next_cursor": page.next_cursor}

    @app.get("/v1/model-connections/{connection_id}/models")
    def models(connection_id: str, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> dict[str, Any]:
        row = owned_connection(conn, p.account_id, connection_id)
        profile = gateway.profile(row.provider)
        return {"items": list(profile.models) if profile is not None else []}

    @app.get("/v1/model-connections/{connection_id}/history")
    def verification_history(connection_id: str, p: Principal = Depends(principal_dep),
                             conn: Connection = Depends(conn_dep)) -> dict[str, Any]:
        row = owned_connection(conn, p.account_id, connection_id)
        rows = conn.execute(
            text(
                "SELECT status, error_code, verified_at, duration_ms, created_at "
                "FROM model_connection_verification_history "
                "WHERE model_connection_id=:c ORDER BY created_at DESC"
            ),
            {"c": row.id},
        ).all()
        return {"items": [{
            "status": r.status, "error_code": r.error_code,
            "verified_at": r.verified_at.isoformat() if r.verified_at else None,
            "duration_ms": r.duration_ms, "created_at": r.created_at.isoformat(),
        } for r in rows]}

    @app.delete("/v1/model-connections/{connection_id}", status_code=204)
    def revoke_connection(connection_id: str, idempotency_key: idempotency.IdempotencyKey,
                          p: Principal = Depends(verify_principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> Response:
        # The replay is answered before the ownership lookup: a revoked connection is no longer returned by
        # the ownership lookup, so a retry of a successful delete replays the 204.
        done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="model_connection.delete",
                                 key=idempotency_key,
                                 payload={"connection_id": str(parse_id(connection_id) or connection_id)})
        if (stored := done.stored()) is not None:
            return done.replay(stored)
        row = owned_connection(conn, p.account_id, connection_id, lock=True)
        conn.info.setdefault(PENDING_CONNECTION_CHANGES, []).append((None, row.secret_ref))
        conn.execute(
            text("UPDATE model_connections SET status='revoked', revoked_at=now(), updated_at=now(), "
                 "verification_attempt_id=NULL, verification_deadline=NULL WHERE id=:i"),
            {"i": row.id},
        )
        audit.record(conn, event_type="model_connection.revoke", outcome="allowed", actor_id=p.account_id, target_id=str(row.id))
        done.record(status_code=204)
        return JSONResponse(status_code=204, content=None)

    def _findings(conn: Connection, project_id: Any, run_id: Any, *, after: list[str] | None = None,
                  fetch: int | None = None, finding_id: Any = None) -> list[dict[str, Any]]:
        """Findings of one run in (weakness, finding, occurrence) order; ``after`` and ``fetch`` page it (keyset).

        ``finding_id`` narrows the query to one finding's occurrences, so a single-finding read costs the same whether
        the run has one finding or ten thousand, instead of reading the whole run and filtering in Python. The evidence
        of the whole page is one query too: a page of two hundred findings used to run two hundred evidence queries.
        """
        occ = conn.execute(
            text("SELECT o.id AS occ_id, f.id AS finding_id, f.weakness_id, o.validation_state, o.observation_state, "
                 "r.severity, r.priority, r.confidence, r.score FROM finding_occurrences o "
                 "JOIN findings f ON f.project_id=o.project_id AND f.id=o.finding_id "
                 "LEFT JOIN risk_assessments r ON r.project_id=o.project_id AND r.occurrence_id=o.id "
                 "WHERE o.project_id=:p AND o.run_id=:r "
                 "AND (CAST(:w AS text) IS NULL OR (f.weakness_id, f.id, o.id) > (CAST(:w AS text), CAST(:f AS uuid), CAST(:o AS uuid))) "
                 "AND (CAST(:fid AS uuid) IS NULL OR o.finding_id = CAST(:fid AS uuid)) "
                 "ORDER BY f.weakness_id, f.id, o.id LIMIT CAST(:l AS bigint)"),
            {"p": project_id, "r": run_id, "l": fetch, "w": after[0] if after else None,
             "f": after[1] if after else None, "o": after[2] if after else None, "fid": finding_id}).all()
        if not occ:
            return []
        # One query for the page's evidence, grouped by occurrence. Reading it per occurrence made the list cost grow
        # with the page: two hundred findings meant two hundred extra statements, the same defect #40 fixed for a
        # single finding, and the same answer applies here.
        evidence = conn.execute(
            text("SELECT fe.occurrence_id, e.id, e.locator, e.content_digest, e.source_kind FROM finding_evidence fe "
                 "JOIN evidence e ON e.project_id=fe.project_id AND e.run_id=fe.run_id AND e.id=fe.evidence_id "
                 "WHERE fe.project_id=:p AND fe.occurrence_id IN :ids ORDER BY fe.occurrence_id, e.id")
            .bindparams(bindparam("ids", expanding=True)),
            {"p": project_id, "ids": [o.occ_id for o in occ]}).all()
        by_occurrence: dict[Any, list[dict[str, Any]]] = {}
        for e in evidence:
            by_occurrence.setdefault(e.occurrence_id, []).append(
                {"id": str(e.id), "locator": e.locator, "content_digest": e.content_digest, "source_kind": e.source_kind})
        out = []
        for o in occ:
            out.append({
                "finding_id": str(o.finding_id), "occurrence_id": str(o.occ_id), "weakness_id": o.weakness_id,
                "validation_state": o.validation_state, "observation_state": o.observation_state,
                "severity": o.severity or "unassessed", "priority": o.priority or "triage",
                "confidence": o.confidence, "score": float(o.score) if o.score is not None else None,
                # Locators and digests only. Source snippets are never stored or returned.
                "evidence": by_occurrence.get(o.occ_id, []),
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
        # One finding is one row plus its evidence: the run's other findings are never read for this route.
        for f in _findings(conn, proj.id, v.run_id, finding_id=parse_id(finding_id) or uuid.UUID(int=0)):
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
