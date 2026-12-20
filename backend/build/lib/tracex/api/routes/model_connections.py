"""Model connection routes: create, rotate, verify, list, catalogue, verification history and revoke.

The lifecycle, including the stored key and what happens to it when the request ends, is in
``modules/model_connections/service.py``. These handlers validate, authorize, call it and map the answer; no response
carries a secret reference or key material.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any

from fastapi import Depends, FastAPI, Query, Response
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import Connection, text

from tracex.agents.models.gateway import ModelGateway
from tracex.api import idempotency
from tracex.api.deps import Deps
from tracex.core.errors import Unprocessable
from tracex.core.ids import parse_id
from tracex.core.model_connections import (
    ModelConnection,
    VerificationResult,
    verification_message,
)
from tracex.core.pagination import decode_cursor, page_size, paginate, ts_key
from tracex.infrastructure.secrets.store import SecretStore
from tracex.modules.model_connections import service
from tracex.modules.model_connections.verification import ConnectionVerificationService, owned_connection
from tracex.security.authorization import Principal


class ConnectionVerification(VerificationResult):
    id: uuid.UUID
    capability: dict[str, Any]
    created_at: datetime


class ConnectionIn(BaseModel):
    provider: str = Field(min_length=1, max_length=40)
    api_key: SecretStr = Field(min_length=8, max_length=512)  # never echoed back or logged


class ProviderListOut(BaseModel):
    items: list[str]  # the provider ids a connection may name, as the catalogue defines them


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


def register(app: FastAPI, d: Deps, *, gateway: ModelGateway, secrets: SecretStore,
             check_verify_rate: Callable[[Principal], None]) -> None:
    principal_dep, conn_dep, verify_principal_dep = d.principal_dep, d.conn_dep, d.verify_principal_dep
    limits, secret, engine = d.limits, d.secret, d.engine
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
        row = service.create(conn, secrets=secrets, account_id=p.account_id, provider=body.provider,
                             api_key=body.api_key.get_secret_value(), capability=spec.capability)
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
        updated = service.rotate(conn, secrets=secrets, account_id=p.account_id, connection_id=connection_id,
                                 api_key=body.api_key.get_secret_value())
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
        after = decode_cursor(secret, scope, cursor, 2) if cursor else None
        rows = conn.execute(
            text("SELECT id,provider,status,capability,created_at,verified_at,verification_error_code,verification_duration_ms "
                 "FROM model_connections WHERE account_id=:a AND revoked_at IS NULL "
                 "AND (CAST(:ts AS timestamptz) IS NULL OR (created_at, id) > (CAST(:ts AS timestamptz), CAST(:id AS uuid))) "
                 "ORDER BY created_at,id LIMIT :l"),
            {"a": p.account_id, "l": size + 1, "ts": after[0] if after else None, "id": after[1] if after else None}).all()
        page = paginate(rows, size, secret, scope, lambda r: [ts_key(r.created_at), str(r.id)])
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
        service.revoke(conn, account_id=p.account_id, connection_id=connection_id)
        done.record(status_code=204)
        return Response(status_code=204)  # a 204 carries no body: JSONResponse would render b"null" under a zero length
