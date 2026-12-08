"""The request envelope: one request id, the security headers, the metrics and the error mapping.

Every answer leaves through here, including the ones no route sees: a body over the size its header announces, a pool
timeout, a statement timeout, an exception nothing mapped. The request id and the security headers are added to all of them, so an early
rejection cannot be told apart from an ordinary answer by which headers it carries.
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import Engine
from sqlalchemy.exc import TimeoutError as PoolTimeout

from tracex.api.errors import status_for
from tracex.core.errors import DomainError, Malformed, Unavailable, Unprocessable
from tracex.core.limits import Limits
from tracex.infrastructure.database.session import is_statement_timeout
from tracex.infrastructure.observability import metrics
from tracex.infrastructure.observability.logging import request_id_var

log = logging.getLogger("tracex.api")
REQUEST_ID_RE = re.compile(r"[A-Za-z0-9_.-]{8,64}")
#: The streaming upload path carries its own bound, the size its intent declared, so it is not counted here. nginx
#: keeps its proxy limit for it as well.
UPLOAD_PATH_SUFFIX = "/content"

#: Added to every answer. A page this API serves is data, never a document: nothing here may be framed, sniffed,
#: cached or read as another type.
SECURITY_HEADERS: tuple[tuple[str, str], ...] = (
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "no-referrer"),
    ("Cache-Control", "no-store"),
    ("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"),
)


def _err(status: int, code: str, message: str, retryable: bool = False) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"code": code, "message": message, "request_id": request_id_var.get(), "retryable": retryable},
    )


async def _answer(request: Request, call_next: Callable[[Request], Awaitable[Any]], limits: Limits) -> Any:
    """The route's answer, or the envelope's answer for a request that never reached one."""
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > limits.max_json_body_bytes and not request.url.path.endswith(UPLOAD_PATH_SUFFIX):
        return _err(413, "limit_exceeded", "Request body is too large.")
    try:
        return await call_next(request)
    except DomainError as exc:  # raised inside dependencies/middleware-level code
        return _err(status_for(exc), exc.code, exc.message, exc.retryable)
    except PoolTimeout:  # no connection came free within pool_timeout: a service condition, not a bug
        log.error("database pool exhausted", exc_info=True)
        return _err(status_for(Unavailable()), Unavailable.code, "The service is busy; retry shortly.", retryable=True)
    except Exception as exc:  # noqa: BLE001
        if is_statement_timeout(exc):  # a query hit its bound: the same service condition, told the same way
            log.error("statement timeout", exc_info=True)
            return _err(status_for(Unavailable()), Unavailable.code, "The service is busy; retry shortly.", retryable=True)
        log.error("unhandled error", exc_info=True)
        return _err(500, "internal_error", "Something went wrong.")


def install(app: FastAPI, *, engine: Engine, limits: Limits) -> None:
    """Put the envelope around every route, and the error mapping behind it."""
    @app.middleware("http")
    async def envelope(request: Request, call_next: Callable[[Request], Awaitable[Any]]) -> Any:
        # A well-formed id from the edge proxy is kept, so one id follows a request from the browser's proxy through
        # the API and into its audit rows. Anything else is replaced: an id is written into logs and audit rows.
        incoming = request.headers.get("x-request-id", "")
        rid = incoming if REQUEST_ID_RE.fullmatch(incoming) else uuid.uuid4().hex
        request_id_var.set(rid)
        started = time.monotonic()
        response = await _answer(request, call_next, limits)
        metrics.observe("http_request_seconds", time.monotonic() - started, method=request.method,
                        status_class=f"{response.status_code // 100}xx")
        response.headers["X-Request-Id"] = rid
        for name, value in SECURITY_HEADERS:
            response.headers[name] = value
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
