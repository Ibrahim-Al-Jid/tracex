"""Email and password authentication routes (ADR-015) plus session and logout. The domain is in
``modules/identity/service.py``."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import Connection

from tracex.api.deps import Deps
from tracex.core.errors import Forbidden, Malformed, Unauthenticated
from tracex.modules.identity import reset, service, sessions
from tracex.security.authorization import Principal
from tracex.security.rate_limit import client_key
from tracex.security.session_policy import COOKIE_NAME, csrf_for, origin_ok

log = logging.getLogger("tracex.api")
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
BAD_CREDENTIALS = "Email or password is incorrect, or the account is temporarily locked."


class RegisterIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=1024)
    display_name: str | None = Field(default=None, max_length=100)


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=1024)


class ResetRequestIn(BaseModel):
    email: str = Field(max_length=254)


class ResetConfirmIn(BaseModel):
    token: str = Field(max_length=200)
    new_password: str = Field(max_length=1024)


def register(app: FastAPI, d: Deps, delivery: reset.ResetDelivery) -> None:
    engine, settings, now, limiter, secret, audit_denied, principal_dep, conn_dep = d.engine, d.settings, d.now, d.limiter, d.secret, d.audit_denied, d.principal_dep, d.conn_dep

    def _cookie(resp: Response, value: str) -> None:
        resp.set_cookie(COOKIE_NAME, value, max_age=settings.session_ttl_seconds, path="/", httponly=True,
                        secure=settings.cookie_secure, samesite="lax")

    def _pre_session(request: Request, bucket: str) -> None:
        """Pre-session POSTs have no CSRF token yet: Origin is required and the caller is rate limited.

        This runs before the body is looked at, so a refused caller never reaches a password comparison or a database
        read, and an attempt that is over budget does not spend one of the account's lockout slots.
        """
        if not origin_ok(request.headers.get("origin"), settings.allowed_origins):
            audit_denied("csrf.origin", None)
            raise Forbidden("Origin not allowed.")
        limiter.check(bucket, client_key(request, settings.trusted_proxies))

    @app.post("/auth/register", status_code=201)
    def register_account(body: RegisterIn, request: Request) -> dict[str, str]:
        _pre_session(request, "register")
        with engine.begin() as c:
            account_id = service.register(c, email=body.email, password=body.password,
                                          display_name=body.display_name, settings=settings)
        return {"account_id": str(account_id)}

    @app.post("/auth/login")
    def login(body: LoginIn, request: Request) -> Response:
        _pre_session(request, "login")
        with engine.begin() as c:  # commits even on failure so the failure counter and the lock persist
            outcome = service.sign_in(c, email=body.email, password=body.password, now=now(), settings=settings,
                                      current_token=request.cookies.get(COOKIE_NAME))
        token = outcome.token
        if token is None:
            audit_denied("auth.login", outcome.failure_actor)
            raise Unauthenticated(BAD_CREDENTIALS)
        resp = JSONResponse(status_code=204, content=None)
        _cookie(resp, token)
        return resp

    @app.post("/auth/password-reset/request", status_code=202)
    def reset_request(body: ResetRequestIn, request: Request) -> dict[str, str]:
        _pre_session(request, "password_reset")
        with engine.begin() as c:
            email, token = service.request_reset(c, email=body.email, now=now(), settings=settings)
        if token and email:
            try:
                delivery.deliver(email, token)
            except Exception:  # delivery trouble must not change the response (no enumeration); never log the token
                log.error("password reset delivery failed")
        return {"status": "accepted"}

    @app.post("/auth/password-reset/confirm", status_code=204)
    def reset_confirm(body: ResetConfirmIn, request: Request) -> Response:
        _pre_session(request, "password_reset")
        with engine.begin() as c:
            account_id = service.confirm_reset(c, token=body.token, new_password=body.new_password, now=now(),
                                               settings=settings)
        if account_id is None:
            audit_denied("auth.password_reset", None)
            raise Malformed("Reset token is invalid or expired.", code="invalid_reset_token")
        return Response(status_code=204)

    @app.get("/v1/session")
    def get_session(p: Principal = Depends(principal_dep)) -> dict[str, Any]:
        return {"account_id": str(p.account_id), "csrf_token": csrf_for(secret, p.token_hash)}

    @app.post("/v1/logout", status_code=204)
    def logout(p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> JSONResponse:
        sessions.revoke(conn, p.token_hash, now())
        r = JSONResponse(status_code=204, content=None)
        r.delete_cookie(COOKIE_NAME)
        return r
