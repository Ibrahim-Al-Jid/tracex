"""Shared dependencies handed to every route module."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, Engine

from tracex.core.limits import Limits
from tracex.core.settings import Settings
from tracex.infrastructure.storage.objects import ObjectStore
from tracex.security.authorization import Principal
from tracex.security.rate_limit import Limiter

COMMITTED_EARLY = "tracex.api.committed_early"


def commit_before_answering(conn: Connection) -> None:
    """Commit the request transaction inside the route, so what the answer names is readable at once.

    The transaction otherwise commits in ``conn_dep``'s teardown, and the response is sent before that teardown runs
    (``envelope`` is a ``BaseHTTPMiddleware``: it forwards the response and then waits for the downstream app to
    finish). A client that reads back an id it was just given can therefore miss the row. A route whose answer hands
    back a new id and whose caller may read it straight away commits here instead.
    """
    conn.commit()
    conn.info[COMMITTED_EARLY] = True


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
