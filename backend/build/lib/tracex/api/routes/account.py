"""The account behind the session: what a screen shows about who is signed in."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import Depends, FastAPI
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from tracex.agents.models.gateway import ModelGateway
from tracex.api.deps import Deps
from tracex.core.errors import Unprocessable
from tracex.core.limits import Limits
from tracex.core.model_connections import ModelConnection
from tracex.modules.identity import service
from tracex.modules.model_connections.verification import owned_connection
from tracex.security.authorization import Principal


class AccountModel(BaseModel):
    connection_id: str = Field(min_length=1, max_length=64)
    model_id: str = Field(min_length=1, max_length=200)


class AccountOut(BaseModel):
    id: str
    name: str
    email: str
    #: No avatar is stored: an account has an email and a display name and nothing else, and the field is here so a
    #: screen reads one shape. It answers null until there is a source for it, and the screen shows initials instead.
    avatar_url: str | None
    username: str | None
    created_at: str
    default_model: AccountModel | None
    #: The archive size this server accepts, so the intake screen shows the limit it enforces instead of a copy of it.
    zip_max_compressed_bytes: int


class ProfileIn(BaseModel):
    name: str = Field(max_length=100)
    username: str = Field(min_length=3, max_length=32)


class DefaultModelIn(BaseModel):
    preference: AccountModel | None


def _account(conn: Connection, p: Principal, limits: Limits) -> dict[str, Any]:
    row = conn.execute(text("SELECT id, email, display_name, username, created_at, default_model FROM accounts WHERE id=:a"),
                       {"a": p.account_id}).one()
    return {"id": str(row.id), "name": row.display_name or row.username or row.email.split("@")[0], "email": row.email,
            "avatar_url": None, "username": row.username, "created_at": row.created_at.isoformat(),
            "default_model": row.default_model, "zip_max_compressed_bytes": limits.zip_max_compressed_bytes}


def register(app: FastAPI, d: Deps, gateway: ModelGateway) -> None:
    principal_dep, verify_principal_dep, conn_dep = d.principal_dep, d.verify_principal_dep, d.conn_dep

    @app.get("/v1/account", response_model=AccountOut)
    def account(p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> Any:
        """Read the caller's profile and default review model."""
        return _account(conn, p, d.limits)

    @app.patch("/v1/account", response_model=AccountOut)
    def edit_profile(body: ProfileIn, p: Principal = Depends(principal_dep),
                     conn: Connection = Depends(conn_dep, scope="function")) -> Any:
        service.change_profile(conn, p.account_id, body.name, body.username)
        return _account(conn, p, d.limits)

    @app.put("/v1/account/default-model", response_model=AccountOut)
    async def set_default_model(body: DefaultModelIn, p: Principal = Depends(verify_principal_dep)) -> Any:
        """Choose the model a review uses by default, checked against the connection's own catalogue.

        No connection is held while the provider is asked, and none is created on one thread and used on another: the
        read opens its own short transaction on the thread that runs it, the provider call runs with none open, and the
        write opens its own. The caller is signed in on a connection that is closed before this handler runs
        (ERR-24, UNC-01, IMP-11).
        """
        preference = body.preference

        def read(chosen: AccountModel) -> ModelConnection:
            with d.engine.begin() as conn:
                row = owned_connection(conn, p.account_id, chosen.connection_id)
                connection = ModelConnection(row.provider, row.secret_ref, row.status, id=row.id, account_id=p.account_id)
            # The catalogue read below is a provider round trip: it spends the account's provider bucket, in this thread
            # because the limiter is a synchronous call (IMP-46).
            d.limiter.check("provider_call", str(p.account_id))
            return connection

        if preference is not None:
            connection = await asyncio.to_thread(read, preference)
            if preference.model_id not in await gateway.catalogue(connection):
                raise Unprocessable("This model is no longer available for the connection.")

        def write() -> Any:
            with d.engine.begin() as conn:
                conn.execute(text("UPDATE accounts SET default_model=CAST(:pref AS jsonb) WHERE id=:a"),
                             {"a": p.account_id,
                              "pref": json.dumps(preference.model_dump()) if preference is not None else None})
                return _account(conn, p, d.limits)

        return await asyncio.to_thread(write)
