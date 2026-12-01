"""FastAPI application factory. Every dependency is passed in, so tests build isolated apps."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import Connection, Engine, text

from tracex.core.errors import ApiError, Forbidden, Malformed, NotFound, PayloadTooLarge, Unauthenticated, Unprocessable
from tracex.core.limits import Limits
from tracex.core.settings import Settings
from tracex.infrastructure.observability.logging import request_id_var
from tracex.modules.identity import sessions
from tracex.security import audit
from tracex.security.authorization import Principal, require_project
from tracex.security.rate_limit import DEFAULT_RULES, RateLimiter
from tracex.security.session_policy import COOKIE_NAME, CSRF_HEADER, csrf_for, csrf_ok, origin_ok

log = logging.getLogger("tracex.api")
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _err(status: int, code: str, message: str, retryable: bool = False) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"code": code, "message": message, "request_id": request_id_var.get(), "retryable": retryable},
    )


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


def create_app(engine: Engine, settings: Settings, limits: Limits, clock: Callable[[], datetime] | None = None,
               limiter: RateLimiter | None = None) -> FastAPI:
    now = clock or (lambda: datetime.now(UTC))
    limiter = limiter or RateLimiter(DEFAULT_RULES)
    secret = settings.require_session_secret()
    app = FastAPI(title="TraceX API", version="0.1.0", docs_url=None, redoc_url=None, openapi_url="/api/openapi.json")

    @app.middleware("http")
    async def envelope(request: Request, call_next):  # type: ignore[no-untyped-def]
        rid = uuid.uuid4().hex
        request_id_var.set(rid)
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > limits.max_json_body_bytes and not request.url.path.endswith("/content"):
            return _err(413, "limit_exceeded", "Request body is too large.")
        try:
            response = await call_next(request)
        except ApiError as exc:  # raised inside dependencies/middleware-level code
            response = _err(exc.status_code, exc.code, exc.message, exc.retryable)
        except Exception:  # noqa: BLE001
            log.error("unhandled error", exc_info=True)
            response = _err(500, "internal_error", "Something went wrong.")
        response.headers["X-Request-Id"] = rid
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        return response

    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return _err(exc.status_code, exc.code, exc.message, exc.retryable)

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
        with engine.begin() as c:
            yield c

    def principal_dep(request: Request, conn: Connection = Depends(conn_dep)) -> Principal:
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

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/session")
    def get_session(p: Principal = Depends(principal_dep)) -> dict[str, Any]:
        return {"account_id": str(p.account_id), "csrf_token": csrf_for(secret, p.token_hash)}

    @app.post("/api/session/logout", status_code=204)
    def logout(p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> JSONResponse:
        sessions.revoke(conn, p.token_hash, now())
        r = JSONResponse(status_code=204, content=None)
        r.delete_cookie(COOKIE_NAME)
        return r

    def _project(row: Any) -> dict[str, Any]:
        return {"id": str(row.id), "name": row.name, "state": row.state, "created_at": row.created_at.isoformat()}

    @app.post("/api/projects", status_code=201)
    def create_project(body: ProjectIn, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> dict[str, Any]:
        row = conn.execute(
            text("INSERT INTO projects(account_id,name) VALUES (:a,:n) RETURNING id,name,state,created_at"),
            {"a": p.account_id, "n": body.name.strip()},
        ).one()
        audit.record(conn, event_type="project.create", outcome="allowed", actor_id=p.account_id, project_id=row.id)
        return _project(row)

    @app.get("/api/projects")
    def list_projects(p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep), limit: int = 0,
                      offset: int = 0) -> dict[str, Any]:
        size = min(limit or limits.page_size_default, limits.page_size_max)
        rows = conn.execute(
            text("SELECT id,name,state,created_at FROM projects WHERE account_id=:a AND state='active' "
                 "ORDER BY created_at, id LIMIT :l OFFSET :o"),
            {"a": p.account_id, "l": size, "o": max(offset, 0)},
        ).all()
        return {"items": [_project(r) for r in rows], "limit": size, "offset": max(offset, 0)}

    @app.get("/api/projects/{project_id}")
    def get_project(project_id: str, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> dict[str, Any]:
        return _project(project_for(conn, p, project_id))

    @app.delete("/api/projects/{project_id}", status_code=202)
    def delete_project(project_id: str, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> dict[str, str]:
        row = project_for(conn, p, project_id)
        # Becomes inaccessible immediately; the purge job is deferred (docs/foundation/known-gaps.md).
        conn.execute(text("UPDATE projects SET state='deleting', updated_at=:n WHERE id=:i"), {"n": now(), "i": row.id})
        audit.record(conn, event_type="project.delete", outcome="allowed", actor_id=p.account_id, project_id=row.id)
        return {"state": "deleting"}

    _ = NotFound, PayloadTooLarge
    return app
