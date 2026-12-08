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
