"""Construction of the services one application instance runs on.

``create_app`` receives every service as an argument, so a test builds its own and nothing global is reached at import
time. This module is the one place the real ones are built from settings.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import Engine

from tracex.bootstrap.storage import build_store
from tracex.core.limits import Limits
from tracex.core.settings import Settings
from tracex.infrastructure.secrets.store import SecretStore
from tracex.infrastructure.storage.objects import ObjectStore
from tracex.intelligence.models import wiring
from tracex.intelligence.models.gateway import ModelGateway
from tracex.modules.github_intake.client import DisabledGitHubClient, GitHubClient, LazyKeyGitHubClient
from tracex.modules.identity.reset import ResetDelivery, delivery_from_settings
from tracex.security.rate_limit import DEFAULT_RULES, Limiter, PostgresRateLimiter


@dataclass(frozen=True)
class Services:
    limiter: Limiter
    store: ObjectStore
    secrets: SecretStore
    reset_delivery: ResetDelivery
    gateway: ModelGateway
    github: GitHubClient
    #: True only when the client was handed in. A route that registers an installation by its numeric id is for a
    #: trusted client, and the shipped App client is not one.
    github_is_trusted: bool


def build_services(
    engine: Engine,
    settings: Settings,
    limits: Limits,
    *,
    limiter: Limiter | None = None,
    store: ObjectStore | None = None,
    secrets: SecretStore | None = None,
    reset_delivery: ResetDelivery | None = None,
    model_gateway: ModelGateway | None = None,
    github: GitHubClient | None = None,
) -> Services:
    limiter = limiter or PostgresRateLimiter(engine, DEFAULT_RULES)
    store = store or build_store(settings)
    if secrets is None:
        secrets = wiring.secret_store(settings)
    gateway = model_gateway or wiring.build_gateway(engine, settings, limits, secrets=secrets)
    github_is_trusted = github is not None
    if github is None:
        if settings.github_enabled:
            key_ref = settings.require_github_key_ref()
            github = LazyKeyGitHubClient(settings.github_app_id, lambda: secrets.get(key_ref), settings.github_timeout_seconds)
        else:
            github = DisabledGitHubClient()
    return Services(
        limiter=limiter,
        store=store,
        secrets=secrets,
        reset_delivery=reset_delivery or delivery_from_settings(settings),
        gateway=gateway,
        github=github,
        github_is_trusted=github_is_trusted,
    )
