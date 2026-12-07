"""The account behind the session: what a screen shows about who is signed in."""

from __future__ import annotations

from typing import Any

from fastapi import Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import Connection, text

from tracex.api.deps import Deps
from tracex.security.authorization import Principal


class AccountOut(BaseModel):
    id: str
    name: str
    email: str
    #: No avatar is stored: an account has an email and a display name and nothing else, and the field is here so a
    #: screen reads one shape. It answers null until there is a source for it, and the screen shows initials instead.
    avatar_url: str | None


def register(app: FastAPI, d: Deps) -> None:
    principal_dep, conn_dep = d.principal_dep, d.conn_dep

    @app.get("/v1/account", response_model=AccountOut)
    def account(p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> Any:
        """The caller's own name, email and avatar.

        A display name is optional and sign-up does not ask for one, so the name falls back to the part of the email
        before the @: a screen with a blank heading reads as a broken account, and this is the one thing the account
        already knows.
        """
        row = conn.execute(text("SELECT id, email, display_name FROM accounts WHERE id=:a"),
                           {"a": p.account_id}).one()
        name = row.display_name or row.email.split("@")[0]
        return {"id": str(row.id), "name": name, "email": row.email, "avatar_url": None}
