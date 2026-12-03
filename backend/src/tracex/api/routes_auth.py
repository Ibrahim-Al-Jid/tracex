"""Email and password authentication routes (ADR-015) plus session and logout."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from tracex.api.deps import Deps
from tracex.core.errors import Conflict, Forbidden, Malformed, Unauthenticated, Unprocessable
from tracex.modules.identity import passwords, reset, sessions
from tracex.security import audit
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
        """Pre-session POSTs have no CSRF token yet: Origin is required and the caller is rate limited."""
        if not origin_ok(request.headers.get("origin"), settings.allowed_origins):
            audit_denied("csrf.origin", None)
            raise Forbidden("Origin not allowed.")
        limiter.check(bucket, client_key(request, settings.trusted_proxies))

    def _check_password(pw: str) -> None:
        if not settings.password_min_length <= len(pw) <= settings.password_max_length:
            raise Unprocessable(f"Password must be {settings.password_min_length} to {settings.password_max_length} characters.",
                                code="weak_password")

    @app.post("/auth/register", status_code=201)
    def register_account(body: RegisterIn, request: Request) -> dict[str, str]:
        _pre_session(request, "register")
        email = passwords.normalise_email(body.email)
        if email is None:
            raise Unprocessable("Email address is not valid.", code="invalid_email")
        _check_password(body.password)
        pw_hash = passwords.hash_password(body.password)
        with engine.begin() as c:
            row = c.execute(
                text("INSERT INTO accounts(email,password_hash,display_name) VALUES (:e,:h,:d) ON CONFLICT (email) DO NOTHING RETURNING id"),
                {"e": email, "h": pw_hash, "d": body.display_name},
            ).first()
            if row is None:
                raise Conflict("An account with this email already exists.", code="email_taken")
            audit.record(c, event_type="auth.register", outcome="allowed", actor_id=row.id)
        return {"account_id": str(row.id)}

    @app.post("/auth/login")
    def login(body: LoginIn, request: Request) -> Response:
        _pre_session(request, "login")
        email = passwords.normalise_email(body.email) or ""
        t = now()
        token: str | None = None
        failure_actor = None
        with engine.begin() as c:  # commits even on failure so the failure counter and lock persist
            acc = c.execute(
                text("SELECT id,password_hash,status,locked_until FROM accounts WHERE email=:e FOR UPDATE"), {"e": email}
            ).first() if email else None
            ok = passwords.verify_password(acc.password_hash if acc else None, body.password)
            locked = bool(acc and acc.locked_until and acc.locked_until > t)
            if acc and ok and not locked and acc.status == "active":
                if passwords.needs_rehash(acc.password_hash):
                    c.execute(text("UPDATE accounts SET password_hash=:h WHERE id=:a"), {"h": passwords.hash_password(body.password), "a": acc.id})
                c.execute(text("UPDATE accounts SET failed_login_count=0, locked_until=NULL WHERE id=:a"), {"a": acc.id})
                old = sessions.resolve(c, request.cookies.get(COOKIE_NAME), t)
                if old is not None:  # rotation: an earlier session never survives a new login
                    sessions.revoke(c, old.token_hash, t)
                token = sessions.create_session(c, acc.id, t, settings.session_ttl_seconds)
                audit.record(c, event_type="auth.login", outcome="allowed", actor_id=acc.id)
            elif acc and not locked and acc.status == "active":
                n = c.execute(
                    text("UPDATE accounts SET failed_login_count = failed_login_count + 1 WHERE id=:a RETURNING failed_login_count"),
                    {"a": acc.id},
                ).scalar_one()
                if n >= settings.lockout_threshold:
                    c.execute(text("UPDATE accounts SET failed_login_count=0, locked_until=:u WHERE id=:a"),
                              {"u": t + timedelta(seconds=settings.lockout_seconds), "a": acc.id})
                    audit.record(c, event_type="auth.lockout", outcome="denied", actor_id=acc.id)
                failure_actor = acc.id
        if token is None:
            audit_denied("auth.login", failure_actor)
            raise Unauthenticated(BAD_CREDENTIALS)
        resp = JSONResponse(status_code=204, content=None)
        _cookie(resp, token)
        return resp

    @app.post("/auth/password-reset/request", status_code=202)
    def reset_request(body: ResetRequestIn, request: Request) -> dict[str, str]:
        _pre_session(request, "password_reset")
        email = passwords.normalise_email(body.email)
        token = None
        if email:
            with engine.begin() as c:
                acc = c.execute(text("SELECT id FROM accounts WHERE email=:e AND status='active'"), {"e": email}).first()
                if acc:
                    token = reset.issue(c, acc.id, now(), settings.reset_token_ttl_seconds)
                    audit.record(c, event_type="auth.reset_requested", outcome="allowed", actor_id=acc.id)
        if token and email:
            try:
                delivery.deliver(email, token)
            except Exception:  # delivery trouble must not change the response (no enumeration); never log the token
                log.error("password reset delivery failed")
        return {"status": "accepted"}

    @app.post("/auth/password-reset/confirm", status_code=204)
    def reset_confirm(body: ResetConfirmIn, request: Request) -> Response:
        _pre_session(request, "password_reset")
        _check_password(body.new_password)
        pw_hash = passwords.hash_password(body.new_password)
        t = now()
        with engine.begin() as c:
            account_id = reset.consume(c, body.token, t)
            ok = False
            if account_id is not None:
                ok = c.execute(
                    text("UPDATE accounts SET password_hash=:h, failed_login_count=0, locked_until=NULL WHERE id=:a AND status='active' RETURNING id"),
                    {"h": pw_hash, "a": account_id},
                ).first() is not None
            if ok:
                sessions.revoke_all_for_account(c, account_id, t)  # type: ignore[arg-type]
                audit.record(c, event_type="auth.password_reset", outcome="allowed", actor_id=account_id)
        if not ok:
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
