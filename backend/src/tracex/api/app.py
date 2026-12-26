"""FastAPI application factory. Every dependency is passed in, so tests build isolated apps.

The factory composes: services come from ``bootstrap.services``, the request scopes from ``api.deps``, the envelope
from ``api.middleware``, and each route module registers its own paths. Nothing here decides behaviour.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from fastapi import FastAPI
from sqlalchemy import Engine

from tracex import __version__
from tracex.agents.models.gateway import ModelGateway
from tracex.api import contract, middleware
from tracex.api.deps import build_request_deps
from tracex.api.routes import (
    account,
    auth,
    diagnostics,
    evidence,
    findings,
    health,
    inventory,
    model_connections,
    projects,
    reports,
    scans,
    uploads,
)
from tracex.api.routes import contracts as contract_routes
from tracex.api.routes import github as github_routes
from tracex.api.routes import links as link_routes
from tracex.api.routes import observations as observation_routes
from tracex.api.routes import policies as policy_routes
from tracex.bootstrap.services import build_services
from tracex.core.limits import Limits
from tracex.core.settings import Settings
from tracex.infrastructure.secrets.store import SecretStore
from tracex.infrastructure.storage.objects import ObjectStore
from tracex.modules.github_intake.client import GitHubClient
from tracex.modules.identity.reset import ResetDelivery
from tracex.security.rate_limit import Limiter


def create_app(engine: Engine, settings: Settings, limits: Limits, clock: Callable[[], datetime] | None = None,
               limiter: Limiter | None = None, store: ObjectStore | None = None,
               secrets: SecretStore | None = None, reset_delivery: ResetDelivery | None = None,
               model_gateway: ModelGateway | None = None, github: GitHubClient | None = None) -> FastAPI:
    now = clock or (lambda: datetime.now(UTC))
    secret = settings.require_session_secret()
    services = build_services(engine, settings, limits, limiter=limiter, store=store, secrets=secrets,
                              reset_delivery=reset_delivery, model_gateway=model_gateway, github=github)
    app = FastAPI(title="TraceX API", version=__version__, docs_url=None, redoc_url=None, openapi_url="/v1/openapi.json")
    middleware.install(app, engine=engine, limits=limits)
    d = build_request_deps(engine=engine, settings=settings, limits=limits, now=now, limiter=services.limiter,
                           secret=secret, store=services.store, secrets=services.secrets)
    health.register(app, engine)
    account.register(app, d, services.gateway)
    auth.register(app, d, services.reset_delivery)
    projects.register(app, d)
    uploads.register(app, d)
    contract_routes.register(app, d)
    link_routes.register(app, d)
    policy_routes.register(app, d)
    observation_routes.register(app, d)
    scans.register(app, d, services.gateway)
    inventory.register(app, d)
    github_routes.register(app, d, services.github, d.verify_principal_dep, trusted_client=services.github_is_trusted)
    model_connections.register(app, d, gateway=services.gateway, secrets=services.secrets,
                               check_verify_rate=lambda p: services.limiter.check("model_connection", str(p.account_id)))
    findings.register(app, d)
    evidence.register(app, d)
    diagnostics.register(app, d)
    reports.register(app, d)
    # Last, and before anything can read the document: the declarations only the routes know are added to the one the
    # generator builds, so the served contract and the committed file are the same object.
    contract.install(app, d=d)
    return app
