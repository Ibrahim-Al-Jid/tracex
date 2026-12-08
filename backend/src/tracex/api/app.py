"""FastAPI application factory. Every dependency is passed in, so tests build isolated apps."""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import Connection, Engine
from sqlalchemy.exc import TimeoutError as PoolTimeout

from tracex import __version__
from tracex.api import (
    routes_account,
    routes_auth,
    routes_extra,
    routes_github,
    routes_inventory,
    routes_projects,
    routes_scans,
    routes_uploads,
)
from tracex.api.deps import Deps
from tracex.api.errors import status_for
from tracex.core.errors import (
    CommitOnError,
    DomainError,
    Forbidden,
    Malformed,
    NotFound,
    Unauthenticated,
    Unavailable,
    Unprocessable,
)
from tracex.core.limits import Limits
from tracex.core.settings import Settings
from tracex.infrastructure.database.session import is_statement_timeout
from tracex.infrastructure.observability import health as health_mod
from tracex.infrastructure.observability import metrics
from tracex.infrastructure.observability.logging import request_id_var
from tracex.infrastructure.secrets.store import SecretStore
from tracex.infrastructure.storage.objects import LocalObjectStore, ObjectStore
from tracex.intelligence.models import wiring
from tracex.intelligence.models.gateway import ModelGateway
from tracex.modules.github_intake.client import DisabledGitHubClient, GitHubClient, LazyKeyGitHubClient
from tracex.modules.identity import sessions
from tracex.modules.identity.reset import ResetDelivery, delivery_from_settings
from tracex.modules.reviews.service import find_scan
from tracex.security import audit
from tracex.security.authorization import Principal, require_project
from tracex.security.rate_limit import DEFAULT_RULES, Limiter, PostgresRateLimiter
from tracex.security.session_policy import COOKIE_NAME, CSRF_HEADER, csrf_ok, origin_ok

log = logging.getLogger("tracex.api")
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
REQUEST_ID_RE = re.compile(r"[A-Za-z0-9_.-]{8,64}")


def _err(status: int, code: str, message: str, retryable: bool = False) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"code": code, "message": message, "request_id": request_id_var.get(), "retryable": retryable},
    )


def create_app(engine: Engine, settings: Settings, limits: Limits, clock: Callable[[], datetime] | None = None,
               limiter: Limiter | None = None, store: ObjectStore | None = None,
               secrets: SecretStore | None = None, reset_delivery: ResetDelivery | None = None,
               model_gateway: ModelGateway | None = None, github: GitHubClient | None = None) -> FastAPI:
    now = clock or (lambda: datetime.now(UTC))
    limiter = limiter or PostgresRateLimiter(engine, DEFAULT_RULES)
    secret = settings.require_session_secret()
    store = store or LocalObjectStore(settings.object_store_dir)
    if secrets is None:
        secrets = wiring.secret_store(settings)
    model_gateway = model_gateway or wiring.build_gateway(engine, settings, limits, secrets=secrets)
    app = FastAPI(title="TraceX API", version=__version__, docs_url=None, redoc_url=None, openapi_url="/v1/openapi.json")

    @app.middleware("http")
    async def envelope(request: Request, call_next):  # type: ignore[no-untyped-def]
        # A well-formed id from the edge proxy is kept, so one id follows a request from the browser's proxy through
        # the API and into its audit rows. Anything else is replaced: an id is written into logs and audit rows.
        incoming = request.headers.get("x-request-id", "")
        rid = incoming if REQUEST_ID_RE.fullmatch(incoming) else uuid.uuid4().hex
        request_id_var.set(rid)
        started = time.monotonic()
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > limits.max_json_body_bytes and not request.url.path.endswith("/content"):
            return _err(413, "limit_exceeded", "Request body is too large.")
        try:
            response = await call_next(request)
        except DomainError as exc:  # raised inside dependencies/middleware-level code
            response = _err(status_for(exc), exc.code, exc.message, exc.retryable)
        except PoolTimeout:  # no connection came free within pool_timeout: a service condition, not a bug
            log.error("database pool exhausted", exc_info=True)
            response = _err(status_for(Unavailable()), Unavailable.code, "The service is busy; retry shortly.",
                            retryable=True)
        except Exception as exc:  # noqa: BLE001
            if is_statement_timeout(exc):  # a query hit its bound: the same service condition, told the same way
                log.error("statement timeout", exc_info=True)
                response = _err(status_for(Unavailable()), Unavailable.code, "The service is busy; retry shortly.",
                                retryable=True)
            else:
                log.error("unhandled error", exc_info=True)
                response = _err(500, "internal_error", "Something went wrong.")
        metrics.observe("http_request_seconds", time.monotonic() - started, method=request.method,
                        status_class=f"{response.status_code // 100}xx")
        response.headers["X-Request-Id"] = rid
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        return response

    @app.exception_handler(DomainError)
    async def _domain_error(_: Request, exc: DomainError) -> JSONResponse:
        return _err(status_for(exc), exc.code, exc.message, exc.retryable)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        if any(e.get("type") == "json_invalid" for e in exc.errors()):
            return _err(400, Malformed.code, "Malformed JSON body.")
        fields = sorted({".".join(str(p) for p in e["loc"][1:]) for e in exc.errors()})
        return _err(422, Unprocessable.code, "Invalid fields: " + ", ".join(fields))

    def audit_denied(event_type: str, actor_id: uuid.UUID | None, target: str | None = None) -> None:
        """Denials are written in their own transaction: the request transaction rolls back on the error."""
        with engine.begin() as c2:
            audit.record(c2, event_type=event_type, outcome="denied", actor_id=actor_id, target_id=target)

    def project_for(conn: Connection, p: Principal, project_id: str) -> Any:
        try:
            return require_project(conn, p, project_id, audit_denial=False)
        except NotFound:
            audit_denied("project.access", p.account_id, project_id[:64])
            raise

    def conn_dep() -> Any:
        """One connection and one transaction per request, committed before the response is sent.

        Every ``Depends(conn_dep)`` in the app declares ``scope="function"``, and it has to: FastAPI's default
        request scope runs a yield dependency's exit *after* the response has gone to the client, so a route that
        answers 201/202 would answer before its own write was committed and a client reading the new row straight
        away could be told it does not exist. The scope is also part of the dependency cache key, so a call site
        left on the default opens a second connection instead of sharing this one.
        """
        with engine.connect() as c:
            committed = False
            try:
                with c.begin():
                    try:
                        yield c
                    except CommitOnError:
                        c.commit()  # the failure is itself the record; the route asked for this
                        committed = True
                        raise
                committed = True
            finally:
                routes_extra.finish_secret_changes(c, secrets, committed=committed)

    def check_principal(request: Request, conn: Connection) -> Principal:
        p = sessions.resolve(conn, request.cookies.get(COOKIE_NAME), now())
        if p is None:
            raise Unauthenticated("Sign in required.")
        if request.method not in SAFE_METHODS:
            if not origin_ok(request.headers.get("origin"), settings.allowed_origins):
                audit_denied("csrf.origin", p.account_id)
                raise Forbidden("Origin not allowed.")
            if not csrf_ok(secret, p.token_hash, request.headers.get(CSRF_HEADER)):
                audit_denied("csrf.token", p.account_id)
                raise Forbidden("CSRF token missing or invalid.")
            limiter.check("mutation", str(p.account_id))
        return p

    def principal_dep(request: Request, conn: Connection = Depends(conn_dep, scope="function")) -> Principal:
        return check_principal(request, conn)

    def verify_principal_dep(request: Request) -> Principal:
        with engine.connect() as conn:
            return check_principal(request, conn)

    @app.get("/v1/health")
    def health() -> dict[str, str]:
        return health_mod.liveness()  # kept for existing probes; same as /v1/health/live

    @app.get("/v1/health/live")
    def health_live() -> dict[str, str]:
        return health_mod.liveness()

    @app.get("/v1/health/ready")
    def health_ready() -> JSONResponse:
        if health_mod.readiness(engine):
            return JSONResponse(status_code=200, content={"status": "ready"})
        return JSONResponse(status_code=503, content={"status": "not_ready"})


    d = Deps(engine, settings, limits, now, limiter, secret, store, audit_denied, project_for, principal_dep, conn_dep)
    routes_account.register(app, d, model_gateway)
    routes_auth.register(app, d, reset_delivery or delivery_from_settings(settings))
    routes_projects.register(app, d)
    routes_uploads.register(app, d)
    routes_scans.register(app, d, model_gateway)
    routes_inventory.register(app, d)
    trusted_github_client = github is not None
    if github is None:
        if settings.github_enabled:
            key_ref = settings.require_github_key_ref()
            github = LazyKeyGitHubClient(settings.github_app_id, lambda: secrets.get(key_ref), settings.github_timeout_seconds)
        else:
            github = DisabledGitHubClient()
    routes_github.register(app, d, github, verify_principal_dep, trusted_client=trusted_github_client)
    routes_extra.register(app, principal_dep=principal_dep, conn_dep=conn_dep, project_for=project_for,
                          scan_view=find_scan, secrets=secrets, limits=limits, cursor_secret=secret, secret=secret,
                          audit_denied=audit_denied, gateway=model_gateway, engine=engine, verify_principal_dep=verify_principal_dep,
                          check_verify_rate=lambda p: limiter.check("model_connection", str(p.account_id)))
    return app
