# Foundation 0 reference slice extended in Phase 1. See docs/foundation/phase-boundary.md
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
from sqlalchemy import Connection, Engine, text

from tracex.api import idempotency
from tracex.core.errors import NotFound, SecretStoreRefused, Unavailable, Unprocessable
from tracex.core.ids import parse_id
from tracex.core.limits import Limits
from tracex.core.pagination import decode_cursor, page_size, paginate, ts_key
from tracex.infrastructure.secrets.store import SecretStore, SecretStoreDenied, SecretStoreUnavailable
from tracex.intelligence.models.contracts import VerificationResult, verification_message
from tracex.intelligence.models.gateway import ModelConnection, ModelGateway
from tracex.modules.findings import service as findings
from tracex.modules.model_connections.verification import ConnectionVerificationService, owned_connection
from tracex.modules.reviews import report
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
    except SecretStoreDenied:
        # The store refused the deployment's own access: retrying cannot fix a permission, and the key is not the
        # problem, so this is not the retry-later answer a store that did not answer gets.
        raise SecretStoreRefused(
            "The credential store refused the deployment's access. Fix the store permission before saving a key."
        ) from None
    except (OSError, SecretStoreUnavailable):
        raise Unavailable("The model key could not be stored.") from None


class ConnectionVerification(VerificationResult):
    id: uuid.UUID
    capability: dict[str, Any]
    created_at: datetime


class ConnectionIn(BaseModel):
    provider: str = Field(min_length=1, max_length=40)
    api_key: SecretStr = Field(min_length=8, max_length=512)  # never echoed back or logged


class ProviderListOut(BaseModel):
    items: list[str]  # the provider ids a connection may name, as the catalogue defines them


class OverrideIn(BaseModel):
    priority: Literal["P0", "P1", "P2", "P3", "excluded"] | None  # null removes the override
    reason: str = Field(min_length=3, max_length=500)


class RotateIn(BaseModel):
    api_key: SecretStr = Field(min_length=8, max_length=512)  # replaces the stored key; never echoed back


class ConnectionOut(BaseModel):
    id: str
    provider: str
    status: str
    capability: dict[str, Any]
    created_at: str
    verified_at: str | None
    error_code: str | None
    message: str
    duration_ms: int | None


class ConnectionListOut(BaseModel):
    items: list[ConnectionOut]
    next_cursor: str | None


class ModelListOut(BaseModel):
    items: list[str]
    free_items: list[str]


class VerificationHistoryItemOut(BaseModel):
    status: str
    error_code: str | None
    verified_at: str | None
    duration_ms: int | None
    created_at: str


class VerificationHistoryOut(BaseModel):
    items: list[VerificationHistoryItemOut]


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


    @app.post("/v1/model-connections", status_code=201, response_model=ConnectionOut)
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

    @app.post("/v1/model-connections/{connection_id}/rotate", response_model=ConnectionOut)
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

    @app.get("/v1/model-connections/providers", response_model=ProviderListOut)
    def list_providers(p: Principal = Depends(principal_dep)) -> ProviderListOut:
        """The provider ids this deployment accepts, read from the model catalogue the gateway was built with.

        A form that offers a free-text provider can name one nothing serves; this is the same list the gateway dispatches
        to, so it cannot drift from what a connection may actually be created for.
        """
        return ProviderListOut(items=sorted(gateway.selector.profiles))

    @app.get("/v1/model-connections", response_model=ConnectionListOut)
    def list_connections(p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function"),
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

    @app.get("/v1/model-connections/{connection_id}/models", response_model=ModelListOut)
    async def models(connection_id: str, p: Principal = Depends(principal_dep)) -> ModelListOut:
        def read() -> ModelConnection:
            with engine.connect() as conn:
                row = owned_connection(conn, p.account_id, connection_id)
                return ModelConnection(row.provider, row.secret_ref, row.status, id=row.id, account_id=p.account_id)

        connection = await asyncio.to_thread(read)
        found = await gateway.catalogue(connection)
        return ModelListOut(items=list(found), free_items=[model for model, profile in found.items() if profile.free])

    @app.get("/v1/model-connections/{connection_id}/history", response_model=VerificationHistoryOut)
    def verification_history(connection_id: str, p: Principal = Depends(principal_dep),
                             conn: Connection = Depends(conn_dep, scope="function")) -> dict[str, Any]:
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
        return Response(status_code=204)  # a 204 carries no body: JSONResponse would render b"null" under a zero length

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
