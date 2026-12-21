"""Email and password authentication routes (ADR-015) plus session and logout. The domain is in
``modules/identity/service.py``."""

import logging
from collections.abc import Callable

from fastapi import BackgroundTasks, Depends, FastAPI, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import Connection, text

from tracex.api.deps import Deps
from tracex.core.errors import Forbidden, Malformed, Unauthenticated
from tracex.modules.identity import reset, service, sessions
from tracex.security import audit
from tracex.security.authorization import Principal
from tracex.security.rate_limit import client_key
from tracex.security.session_policy import COOKIE_NAME, csrf_for, origin_ok

log = logging.getLogger("tracex.api")
BAD_CREDENTIALS = "Username, email or password is incorrect, or the account is temporarily locked."


class CodeSharingIn(BaseModel):
    share_code_with_models: bool


class CodeSharingOut(BaseModel):
    share_code_with_models: bool


class SessionOut(BaseModel):
    """What the session carries: the caller's account id and the CSRF token the web client echoes on writes (CTR-001)."""

    account_id: str
    csrf_token: str


def register(app: FastAPI, d: Deps, delivery: reset.ResetDelivery) -> None:
    engine, settings, now, limiter, secret, audit_denied, principal_dep, conn_dep = d.engine, d.settings, d.now, d.limiter, d.secret, d.audit_denied, d.principal_dep, d.conn_dep

    # The password limit is configured per deployment, so it is not published as a maximum in this document: a maximum
    # in the schema would be one deployment's number presented as everyone's. The field validates against the effective
    # configured value instead, which is the same number the policy reads (IMP-41). These models are defined here, per
    # app, because that value is configuration; this module has no `from __future__ import annotations`, so the local
    # names resolve when the route signatures are built.
    LIMIT = ("At most the deployment's configured maximum, which is set at runtime and not published in this document.")

    def within_limit(value: str) -> str:
        if len(value) > settings.password_max_length:
            raise ValueError(f"Password must be at most {settings.password_max_length} characters.")
        return value

    class RegisterIn(BaseModel):
        email: str = Field(max_length=254)
        password: str = Field(description=LIMIT)
        display_name: str | None = Field(default=None, max_length=100)
        username: str | None = Field(default=None, max_length=32)

        @field_validator("password")
        @classmethod
        def _within_limit(cls, value: str) -> str:
            return within_limit(value)

    class LoginIn(BaseModel):
        email: str | None = Field(default=None, max_length=254)
        identifier: str | None = Field(default=None, max_length=254)
        password: str = Field(description=LIMIT)

        @field_validator("password")
        @classmethod
        def _within_limit(cls, value: str) -> str:
            return within_limit(value)

    class ResetRequestIn(BaseModel):
        email: str = Field(max_length=254)

    class ResetConfirmIn(BaseModel):
        token: str = Field(max_length=200)
        new_password: str = Field(description=LIMIT)

        @field_validator("new_password")
        @classmethod
        def _within_limit(cls, value: str) -> str:
            return within_limit(value)

    def _cookie(resp: Response, value: str) -> None:
        resp.set_cookie(COOKIE_NAME, value, max_age=settings.session_ttl_seconds, path="/", httponly=True,
                        secure=settings.cookie_secure, samesite="lax")

    def _deliver_reset(email: str, token: str) -> None:
        try:
            delivery.deliver(email, token)
        except Exception:  # delivery trouble must not change the response (no enumeration); never log the token
            log.error("password reset delivery failed")

    def pre_session(bucket: str) -> Callable[..., None]:
        """The guard the pre-session POSTs depend on: Origin is required and the caller is rate limited.

        Declared as a dependency, not called from the handler body, because FastAPI solves dependencies before it
        validates the endpoint's own body parameter: a call inside the handler runs after the body has been parsed and
        validated, so a malformed body was answered 422 without the Origin check and without spending a rate-limit
        token. As a dependency the guard runs first, so a refused caller never reaches a password comparison, a
        database read, or one of the account's lockout slots, whatever the body looks like.
        """
        def check(request: Request) -> None:
            if not origin_ok(request.headers.get("origin"), settings.allowed_origins):
                audit_denied("csrf.origin", None)
                raise Forbidden("Origin not allowed.")
            limiter.check(bucket, client_key(request, settings.trusted_proxies))

        return check

    @app.post("/auth/register", status_code=201, responses={
        201: {"description": "The account exists and is signed in: the session cookie is set and the body is its id.",
              "headers": {"Set-Cookie": {"description": f"`{COOKIE_NAME}`: the session, httpOnly, SameSite=Lax.",
                                         "schema": {"type": "string"}}}},
    })
    def register_account(body: RegisterIn, request: Request, response: Response,
                         _: None = Depends(pre_session("register"))) -> dict[str, str]:
        """Create the account and its first session in one transaction.

        Sign-up used to be two calls: this route made the account and returned its id with no session, and the client
        then called ``/auth/login`` for the cookie. When the second call failed - a rate limit, a database that
        hiccuped, a password the person had retyped differently - the account existed and the person could not get
        into it, and pressing Create account again answered that the email was taken. An account and the session it
        starts with are one thing, so they are made together and the response keeps the shape it had.
        """
        with engine.begin() as c:
            account_id = service.register(c, email=body.email, password=body.password,
                                          display_name=body.display_name, username=body.username, settings=settings)
            token = sessions.create_session(c, account_id, now(), settings.session_ttl_seconds)
        _cookie(response, token)
        return {"account_id": str(account_id)}

    @app.post("/auth/login", status_code=204, responses={
        204: {"description": "Signed in. The session cookie is set and the body is empty.",
              "headers": {"Set-Cookie": {"description": f"`{COOKIE_NAME}`: the session, httpOnly, SameSite=Lax.",
                                         "schema": {"type": "string"}}}},
    })
    def login(body: LoginIn, request: Request, _: None = Depends(pre_session("login"))) -> Response:
        identifier = body.identifier if body.identifier is not None else body.email
        if identifier is None or not identifier.strip():
            raise Unauthenticated(BAD_CREDENTIALS)
        with engine.begin() as c:  # commits even on failure so the failure counter and the lock persist
            outcome = service.sign_in(c, email=identifier, password=body.password, now=now(), settings=settings,
                                      current_token=request.cookies.get(COOKIE_NAME))
        token = outcome.token
        if token is None:
            audit_denied("auth.login", outcome.failure_actor)
            raise Unauthenticated(BAD_CREDENTIALS)
        resp = Response(status_code=204)  # a 204 carries no body: JSONResponse would render b"null" under a zero length
        _cookie(resp, token)
        return resp

    @app.post("/auth/password-reset/request", status_code=202)
    def reset_request(body: ResetRequestIn, request: Request, background: BackgroundTasks,
                      _: None = Depends(pre_session("password_reset"))) -> dict[str, str]:
        with engine.begin() as c:
            email, token = service.request_reset(c, email=body.email, now=now(), settings=settings)
        if token and email:
            # After the response has gone: an SMTP round trip inside the request made a known address answer later
            # than an unknown one, which tells a caller which addresses have an account.
            background.add_task(_deliver_reset, email, token)
        return {"status": "accepted"}

    @app.post("/auth/password-reset/confirm", status_code=204)
    def reset_confirm(body: ResetConfirmIn, request: Request,
                      _: None = Depends(pre_session("password_reset"))) -> Response:
        with engine.begin() as c:
            account_id = service.confirm_reset(c, token=body.token, new_password=body.new_password, now=now(),
                                               settings=settings)
        if account_id is None:
            audit_denied("auth.password_reset", None)
            raise Malformed("Reset token is invalid or expired.", code="invalid_reset_token")
        return Response(status_code=204)

    @app.get("/v1/session", response_model=SessionOut)
    def get_session(p: Principal = Depends(principal_dep)) -> SessionOut:
        return SessionOut(account_id=str(p.account_id), csrf_token=csrf_for(secret, p.token_hash))

    @app.get("/v1/account/code-sharing", response_model=CodeSharingOut)
    def get_code_sharing(p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> dict[str, bool]:
        value = conn.execute(text("SELECT share_code_with_models FROM accounts WHERE id=:a"), {"a": p.account_id}).scalar_one()
        return {"share_code_with_models": bool(value)}

    @app.put("/v1/account/code-sharing", response_model=CodeSharingOut)
    def set_code_sharing(body: CodeSharingIn, p: Principal = Depends(principal_dep),
                         conn: Connection = Depends(conn_dep, scope="function")) -> dict[str, bool]:
        """Choose whether a scan that uses a model may send source code to it. Off by default.

        Setting the same value twice changes nothing, so the route needs no Idempotency-Key. The worker asks
        ``seam.share_code_for_run`` before every task of a run, so the change follows it before the next task:
        turning it off mid-scan stops source going out for the remaining tasks.
        """
        before = conn.execute(text("SELECT share_code_with_models FROM accounts WHERE id=:a FOR UPDATE"),
                              {"a": p.account_id}).scalar_one()
        if bool(before) != body.share_code_with_models:
            conn.execute(text("UPDATE accounts SET share_code_with_models=:v, updated_at=now() WHERE id=:a"),
                         {"v": body.share_code_with_models, "a": p.account_id})
            audit.record(conn, event_type="account.code_sharing_on" if body.share_code_with_models else "account.code_sharing_off",
                         outcome="allowed", actor_id=p.account_id, target_id=str(p.account_id))
        return {"share_code_with_models": body.share_code_with_models}

    @app.post("/v1/logout", status_code=204, responses={
        204: {"description": "Signed out. The session is revoked and its cookie cleared.",
              "headers": {"Set-Cookie": {"description": f"`{COOKIE_NAME}`, expired: the browser drops the session.",
                                         "schema": {"type": "string"}}}},
    })
    def logout(p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> Response:
        sessions.revoke(conn, p.token_hash, now())
        r = Response(status_code=204)  # a 204 carries no body: JSONResponse would render b"null" under a zero length
        r.delete_cookie(COOKIE_NAME)
        return r
