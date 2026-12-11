"""Claim and finish account-scoped verification without holding a transaction on provider I/O."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any, Protocol
from uuid import UUID, uuid4

from sqlalchemy import Connection, Engine, Row, func, select, update

from tracex.core.errors import Conflict, NotFound
from tracex.core.ids import parse_id
from tracex.core.model_connections import ModelConnection, VerificationResult
from tracex.infrastructure.database.schema import model_connection_verification_history as history
from tracex.infrastructure.database.schema import model_connections as connections
from tracex.security import audit


def owned_connection(conn: Connection, account_id: UUID, connection_id: str, *, lock: bool = False) -> Row[Any]:
    cid = parse_id(connection_id)
    if cid is None:
        raise NotFound()
    query = select(connections).where(
        connections.c.id == cid, connections.c.account_id == account_id, connections.c.revoked_at.is_(None),
    )
    row = conn.execute(query.with_for_update() if lock else query).first()
    if row is None:
        raise NotFound()
    return row


def is_current_ready(engine: Engine, connection: ModelConnection) -> bool:
    if connection.id is None or connection.account_id is None:
        return False
    query = select(connections.c.id).where(
        connections.c.id == connection.id, connections.c.account_id == connection.account_id,
        connections.c.provider == connection.provider, connections.c.secret_ref == connection.secret_ref,
        connections.c.status == "ready", connections.c.revoked_at.is_(None),
    )
    with engine.connect() as conn:
        return conn.scalar(query) is not None


class Verifier(Protocol):
    """What this module needs from the model layer: one call, and the vocabulary it answers in.

    Stated here rather than imported, so the module that owns the connection rows never imports the layer that talks
    to providers. ``ModelGateway`` satisfies it without knowing this exists.
    """

    verification_timeout: float

    async def verify(self, connection: ModelConnection) -> VerificationResult: ...


class ConnectionVerificationService:
    def __init__(self, engine: Engine, gateway: Verifier) -> None:
        self.engine = engine
        self.gateway = gateway

    async def verify(self, account_id: UUID, connection_id: str) -> Row[Any]:
        attempt_id = uuid4()
        connection = await asyncio.to_thread(self._claim, account_id, connection_id, attempt_id)
        result = await self.gateway.verify(connection)
        return await asyncio.to_thread(self._finish, connection, attempt_id, result)

    def _claim(self, account_id: UUID, connection_id: str, attempt_id: UUID) -> ModelConnection:
        with self.engine.begin() as conn:
            # owned_connection already excludes revoked rows (revoked_at is set with status 'revoked'), so a
            # revoked connection answers 404 here; there is no second status check to make.
            row = owned_connection(conn, account_id, connection_id, lock=True)
            now = conn.execute(select(func.clock_timestamp())).scalar_one()
            if row.status == "verifying" and row.verification_deadline > now:
                raise Conflict("Verification is already in progress.")
            conn.execute(update(connections).where(connections.c.id == row.id).values(
                status="verifying", verification_attempt_id=attempt_id,
                verification_deadline=now + timedelta(seconds=self.gateway.verification_timeout + 5),
                verified_at=None, verification_error_code=None, verification_duration_ms=None, updated_at=now,
            ))
        return ModelConnection(row.provider, row.secret_ref, "verifying", id=row.id, account_id=account_id)

    def _finish(self, connection: ModelConnection, attempt_id: UUID, result: VerificationResult) -> Row[Any]:
        statement = update(connections).where(
            connections.c.id == connection.id, connections.c.account_id == connection.account_id,
            connections.c.secret_ref == connection.secret_ref, connections.c.status == "verifying",
            connections.c.verification_attempt_id == attempt_id, connections.c.revoked_at.is_(None),
        ).values(
            status=result.status, verification_attempt_id=None, verification_deadline=None, verified_at=result.verified_at,
            verification_error_code=result.error_code, verification_duration_ms=result.duration_ms, updated_at=func.now(),
        ).returning(connections)
        with self.engine.begin() as conn:
            row = conn.execute(statement).first()
            if row is None:
                raise Conflict("The connection changed during verification. Verify the current connection.")
            conn.execute(
                history.insert().values(
                    model_connection_id=connection.id, provider=connection.provider, status=result.status,
                    error_code=result.error_code, verified_at=result.verified_at,
                    duration_ms=result.duration_ms, attempt_id=attempt_id,
                )
            )
            audit.record(conn, event_type="model_connection.verify", outcome="allowed" if result.status == "ready" else "error",
                         actor_id=connection.account_id, target_id=str(connection.id))
        return row
