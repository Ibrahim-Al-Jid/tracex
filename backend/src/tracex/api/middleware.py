"""The request envelope: one request id, the security headers, the body bound, the metrics and the error mapping.

Every answer leaves through here, including the ones no route sees: a body over the bound, a pool timeout, a statement
timeout, an exception nothing mapped. The request id and the security headers are added to all of them, so an early
rejection cannot be told apart from an ordinary answer by which headers it carries.
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any, Final

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import Engine
from sqlalchemy.exc import TimeoutError as PoolTimeout
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from tracex.api.errors import status_for
from tracex.core.errors import DomainError, Malformed, Unavailable, Unprocessable
from tracex.core.limits import Limits
from tracex.infrastructure.database.session import is_statement_timeout
from tracex.infrastructure.observability import metrics
from tracex.infrastructure.observability.logging import request_id_var
from tracex.security import audit

log = logging.getLogger("tracex.api")
REQUEST_ID_RE = re.compile(r"[A-Za-z0-9_.-]{8,64}")
#: Set on the scope when the counting receive has refused a body. FastAPI turns an exception raised while it parses a
#: body into its own 400, so the flag is what the envelope reads to answer the refusal as the 413 it is.
BODY_TOO_LARGE = "tracex.body_too_large"

#: The streaming upload path carries its own bound, the size its intent declared, so it is not counted here. nginx
#: keeps its proxy limit for it as well.
UPLOAD_PATH_SUFFIX = "/content"

#: Routes that bound their own body, and the limit each one bounds it with. The envelope must not preempt one of these
#: with `max_json_body_bytes`: when it did, the smaller of the two bounds was the operative one, and a route's own
#: configured cap could never apply above it. The contract upload is the case that found this - a 5 MiB cap behind a
#: 1 MiB envelope bound refused every document between the two, and named neither.
#:
#: A table of route templates rather than one more suffix on `UPLOAD_PATH_SUFFIX`, because a suffix covers only the
#: routes someone remembered to end that way, and adding a streamed route should not mean remembering.
STREAMED_BODY_ROUTES: Final[tuple[tuple[str, str, str], ...]] = (
    ("POST", "/v1/projects/{project_id}/assets/{asset_id}/contracts", "openapi_or_policy_bytes"),
    ("POST", "/v1/projects/{project_id}/assets/{asset_id}/policies", "openapi_or_policy_bytes"),
)


def _matches(template: str, path: str) -> bool:
    """Whether a route template matches a path, treating a braced segment as one path segment."""
    wanted, given = template.strip("/").split("/"), path.strip("/").split("/")
    if len(wanted) != len(given):
        return False
    return all(w.startswith("{") and w.endswith("}") or w == g for w, g in zip(wanted, given, strict=True))


def self_bounded_limit(method: str, path: str, limits: Limits) -> int | None:
    """The limit a route applies to its own body, or None when the envelope's JSON bound is the one that applies.

    The method is part of the key, not just the path: one route's cap is not another method's licence on the same path.
    The upload path answers None as well: it is bounded by the size its intent declared, which the envelope cannot know.
    """
    if path.endswith(UPLOAD_PATH_SUFFIX):
        return None
    for route_method, template, limit_name in STREAMED_BODY_ROUTES:
        if route_method == method.upper() and _matches(template, path):
            return int(getattr(limits, limit_name))
    return None


def bounds_own_body(method: str, path: str, limits: Limits) -> bool:
    """Whether this path's route bounds its own body, so the envelope's JSON bound is not the one that applies.

    Two ways to be one of these: the upload path, bounded by the size its intent declared, and a route in
    `STREAMED_BODY_ROUTES`, bounded by the limit named there.
    """
    return path.endswith(UPLOAD_PATH_SUFFIX) or self_bounded_limit(method, path, limits) is not None

#: Added to every answer. A page this API serves is data, never a document: nothing here may be framed, sniffed,
#: cached or read as another type.
SECURITY_HEADERS: tuple[tuple[str, str], ...] = (
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "no-referrer"),
    ("Cache-Control", "no-store"),
    ("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"),
)


#: The two answers Starlette produces without a route, mapped to the same codes and sentences a client branches on.
HTTP_ERROR_CODES: Final[dict[int, str]] = {404: "not_found", 405: "method_not_allowed"}
HTTP_ERROR_MESSAGES: Final[dict[int, str]] = {
    404: "There is no such route.",
    405: "That method is not served on this route.",
}


class BodyTooLarge(Exception):
    """Raised by the counting receive when a request body passes the bound before the route has read it all."""


class BodyLimitMiddleware:
    """Bound the bytes an ordinary request may carry, whatever its Content-Length says.

    The header check alone trusts the caller: a chunked body, or a header that understates the body it announces,
    reached the JSON parser unbounded. This counts what actually arrives and stops the request at the bound. It is an
    ASGI middleware rather than a header test because the bytes are the thing being bounded, and the bound is applied
    while the route reads the body, so a body nothing reads costs nothing.
    """

    def __init__(self, app: ASGIApp, *, max_bytes: int,
                 self_bounded: Callable[[str, str], bool] | None = None) -> None:
        self.app = app
        self.max_bytes = max_bytes
        # A route that bounds its own body is not counted here: its cap is the one that applies, and counting it
        # against this bound would make the smaller of the two the operative one. The upload path keeps its own bound
        # by default, so a caller that says nothing still exempts it.
        self.self_bounded = self_bounded or (lambda method, path: path.endswith(UPLOAD_PATH_SUFFIX))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or self.self_bounded(scope["method"], scope["path"]):
            await self.app(scope, receive, send)
            return
        received = 0

        async def counted() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    scope[BODY_TOO_LARGE] = True
                    raise BodyTooLarge()
            return message

        await self.app(scope, counted, send)


def _err(status: int, code: str, message: str, retryable: bool = False,
         headers: dict[str, str] | None = None) -> JSONResponse:
    """The one error answer. ``headers`` carries what the failure itself must say, such as a 405's ``Allow``."""
    return JSONResponse(
        status_code=status,
        content={"code": code, "message": message, "request_id": request_id_var.get(), "retryable": retryable},
        headers=headers,
    )


async def _answer(request: Request, call_next: Callable[[Request], Awaitable[Any]], limits: Limits) -> Any:
    """The route's answer, or the envelope's answer for a request that never reached one."""
    length = request.headers.get("content-length")
    if (length and length.isdigit() and int(length) > limits.max_json_body_bytes
            and not bounds_own_body(request.method, request.url.path, limits)):
        return _err(413, "limit_exceeded", "Request body is too large.")
    try:
        return await call_next(request)
    except BodyTooLarge:
        return _err(413, "limit_exceeded", "Request body is too large.")
    except DomainError as exc:  # raised inside dependencies/middleware-level code
        return _err(status_for(exc), exc.code, exc.message, exc.retryable)
    except PoolTimeout:  # no connection came free within pool_timeout: a service condition, not a bug
        log.error("database pool exhausted", exc_info=True)
        return _err(status_for(Unavailable()), Unavailable.code, "The service is busy; retry shortly.", retryable=True)
    except Exception as exc:  # noqa: BLE001 - a statement timeout answers 503 retryable; anything else is logged and answers 500
        if is_statement_timeout(exc):  # a query hit its bound: the same service condition, told the same way
            log.error("statement timeout", exc_info=True)
            return _err(status_for(Unavailable()), Unavailable.code, "The service is busy; retry shortly.", retryable=True)
        log.error("unhandled error", exc_info=True)
        return _err(500, "internal_error", "Something went wrong.")


def install(app: FastAPI, *, engine: Engine, limits: Limits) -> None:
    """Put the envelope around every route, and the error mapping behind it."""
    # Added before the envelope, so the envelope is the outer one and sees what the bound raises.
    app.add_middleware(BodyLimitMiddleware, max_bytes=limits.max_json_body_bytes,
                       self_bounded=lambda method, path: bounds_own_body(method, path, limits))

    @app.middleware("http")
    async def envelope(request: Request, call_next: Callable[[Request], Awaitable[Any]]) -> Any:
        # A well-formed id from the edge proxy is kept, so one id follows a request from the browser's proxy through
        # the API and into its audit rows. Anything else is replaced: an id is written into logs and audit rows.
        incoming = request.headers.get("x-request-id", "")
        rid = incoming if REQUEST_ID_RE.fullmatch(incoming) else uuid.uuid4().hex
        request_id_var.set(rid)
        started = time.monotonic()
        token = audit.begin_collection()
        try:
            response = await _answer(request, call_next, limits)
        except BaseException:
            audit.end_collection(token)
            raise
        if request.scope.get(BODY_TOO_LARGE):
            # The body passed the bound while the route was reading it. The route's own answer to a body it could not
            # finish reading is not the answer to give: the request is over the bound, and that is what it is told.
            response = _err(413, "limit_exceeded", "Request body is too large.")
        denials = audit.end_collection(token)
        if denials:
            # Written now, after the request's own connection is back in the pool, and before the answer leaves.
            try:
                denials.write(engine)
            except Exception:  # noqa: BLE001 - any failure to record a denial is answered as service-busy, never as an ordinary refusal
                # A denial that cannot be recorded is not served as an ordinary refusal: the caller is told the service
                # could not answer, the same answer a request that could not get a connection gets.
                log.error("denied access could not be recorded", exc_info=True)
                response = _err(status_for(Unavailable()), Unavailable.code, "The service is busy; retry shortly.", retryable=True)
        metrics.observe("http_request_seconds", time.monotonic() - started, method=request.method,
                        status_class=f"{response.status_code // 100}xx")
        response.headers["X-Request-Id"] = rid
        for name, value in SECURITY_HEADERS:
            response.headers[name] = value
        return response

    @app.exception_handler(DomainError)
    async def _domain_error(_: Request, exc: DomainError) -> JSONResponse:
        return _err(status_for(exc), exc.code, exc.message, exc.retryable)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        # Starlette answers an unknown path or a method a route does not serve with `{"detail": ...}`, which is a second
        # error shape in an API that promises one. Nothing else raises this: the domain's failures are DomainError.
        code = HTTP_ERROR_CODES.get(exc.status_code, "http_error")
        # The headers the failure carries go with it: a 405's `Allow` is how a client learns which methods exist, and
        # RFC 9110 requires it. Starlette puts it on the exception, so dropping it here would remove it from the answer.
        return _err(exc.status_code, code, HTTP_ERROR_MESSAGES.get(exc.status_code, "The request could not be served."),
                    headers=dict(exc.headers or {}))

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        if any(e.get("type") == "json_invalid" for e in exc.errors()):
            return _err(400, Malformed.code, "Malformed JSON body.")
        fields = sorted({".".join(str(p) for p in e["loc"][1:]) for e in exc.errors()})
        return _err(422, Unprocessable.code, "Invalid fields: " + ", ".join(fields))
