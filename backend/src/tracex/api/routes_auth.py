"""FastAPI application factory. Every dependency is passed in, so tests build isolated apps."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import Connection, text

from tracex.api.deps import Deps
from tracex.core.errors import (
    Forbidden,
    Unauthenticated,
    Unavailable,
)
from tracex.modules.identity import sessions
from tracex.modules.identity.oidc import OidcClient, OidcConfig
from tracex.security import audit
from tracex.security.authorization import Principal
from tracex.security.session_policy import COOKIE_NAME, csrf_for

log = logging.getLogger("tracex.api")
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def register(app: FastAPI, d: Deps, oidc: OidcClient | None = None) -> None:
    engine, settings, now, limiter, secret, audit_denied, principal_dep, conn_dep = d.engine, d.settings, d.now, d.limiter, d.secret, d.audit_denied, d.principal_dep, d.conn_dep

    if oidc is None and settings.oidc_issuer:
        oidc = OidcClient(OidcConfig(settings.oidc_issuer, settings.oidc_audience, settings.oidc_client_secret.get_secret_value(),
                                     settings.oidc_redirect_uri), secret)
    login_cookie = "tx_login"

    def _cookie(resp: Response, name: str, value: str, max_age: int, path: str = "/") -> None:
        resp.set_cookie(name, value, max_age=max_age, path=path, httponly=True, secure=settings.cookie_secure, samesite="lax")

    @app.get("/api/auth/login", status_code=302)
    def login(request: Request) -> Response:
        if oidc is None:
            raise Unavailable("Sign-in is not configured.")
        limiter.check("login", request.client.host if request.client else "unknown")
        url, sealed = oidc.begin()
        resp = RedirectResponse(url, status_code=302)
        _cookie(resp, login_cookie, sealed, 600, "/api/auth")
        return resp

    @app.get("/api/auth/callback", status_code=302)
    def callback(request: Request, code: str = "", state: str = "") -> Response:
        if oidc is None:
            raise Unavailable("Sign-in is not configured.")
        limiter.check("login", request.client.host if request.client else "unknown")
        try:
            ident = oidc.complete(code, state, request.cookies.get(login_cookie))
        except Unauthenticated:
            audit_denied("auth.login", None)
            raise
        with engine.begin() as c:
            acc = c.execute(
                text("INSERT INTO accounts(issuer,subject,display_name) VALUES (:i,:s,:d) "
                     "ON CONFLICT (issuer,subject) DO UPDATE SET display_name=EXCLUDED.display_name RETURNING id,status"),
                {"i": ident.issuer, "s": ident.subject, "d": ident.display_name}).one()
            if acc.status != "active":
                raise Forbidden("Account is disabled.")
            old = sessions.resolve(c, request.cookies.get(COOKIE_NAME), now())
            if old is not None:  # rotation: an earlier session never survives a new login
                sessions.revoke(c, old.token_hash, now())
            token = sessions.create_session(c, acc.id, now(), settings.session_ttl_seconds)
            audit.record(c, event_type="auth.login", outcome="allowed", actor_id=acc.id)
        resp = RedirectResponse("/", status_code=302)
        _cookie(resp, COOKIE_NAME, token, settings.session_ttl_seconds)
        resp.delete_cookie(login_cookie, path="/api/auth")
        return resp

    @app.get("/api/session")
    def get_session(p: Principal = Depends(principal_dep)) -> dict[str, Any]:
        return {"account_id": str(p.account_id), "csrf_token": csrf_for(secret, p.token_hash)}

    @app.post("/api/session/logout", status_code=204)
    def logout(p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> JSONResponse:
        sessions.revoke(conn, p.token_hash, now())
        r = JSONResponse(status_code=204, content=None)
        r.delete_cookie(COOKIE_NAME)
        return r
