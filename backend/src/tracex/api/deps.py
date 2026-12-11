"""The request scopes every route module is given, and the one place they are built.

`Deps` is the set of callables a route module needs: who is signed in, the transaction the request runs in, the lookup
that scopes one project to its owner, and the record of a refusal. `build_request_deps` builds them once per
application, so the factory composes and the route modules stay thin.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fastapi import Depends, Request
from sqlalchemy import Connection, Engine

from tracex.core.errors import CommitOnError, Forbidden, NotFound, Unauthenticated
from tracex.core.limits import Limits
from tracex.core.settings import Settings
from tracex.infrastructure.secrets.store import SecretStore
from tracex.infrastructure.storage.objects import ObjectStore
from tracex.modules.identity import sessions
from tracex.modules.model_connections import service as model_connections
from tracex.security import audit
from tracex.security.authorization import Principal, require_project
from tracex.security.authz_matrix import SAFE_METHODS
from tracex.security.rate_limit import Limiter
from tracex.security.session_policy import COOKIE_NAME, CSRF_HEADER, csrf_ok, origin_ok


@dataclass(frozen=True)
class Deps:
    engine: Engine
    settings: Settings
    limits: Limits
    now: Callable[[], datetime]
    limiter: Limiter
    secret: bytes
    store: ObjectStore
    audit_denied: Callable[..., None]
    project_for: Callable[[Connection, Principal, str], Any]
    principal_dep: Callable[..., Principal]
    conn_dep: Callable[..., Any]
    verify_principal_dep: Callable[..., Principal]


def build_request_deps(
    *, engine: Engine, settings: Settings, limits: Limits, now: Callable[[], datetime], limiter: Limiter,
    secret: bytes, store: ObjectStore, secrets: SecretStore,
) -> Deps:
    def audit_denied(event_type: str, actor_id: uuid.UUID | None, target: str | None = None) -> None:
        """Record a refusal. Inside a request it is collected and written once the request's connection is released;
        a caller with no request around it writes it here and now."""
        if audit.defer(event_type, actor_id=actor_id, target_id=target):
            return
        with engine.begin() as c2:
            audit.record(c2, event_type=event_type, outcome="denied", actor_id=actor_id, target_id=target)

    def project_for(conn: Connection, p: Principal, project_id: str) -> Any:
        try:
            return require_project(conn, p, project_id, audit_denial=False)
        except NotFound:
            audit_denied("project.access", p.account_id, project_id[:64])
            raise

    def conn_dep() -> Iterator[Connection]:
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
                model_connections.finish_secret_changes(c, secrets, committed=committed)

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

    return Deps(
        engine=engine,
        settings=settings,
        limits=limits,
        now=now,
        limiter=limiter,
        secret=secret,
        store=store,
        audit_denied=audit_denied,
        project_for=project_for,
        principal_dep=principal_dep,
        conn_dep=conn_dep,
        verify_principal_dep=verify_principal_dep,
    )
