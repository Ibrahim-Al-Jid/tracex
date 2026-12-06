"""One place that builds the model gateway, for the two processes that dispatch through it.

The API verifies connections with it and the worker generates with it. Both need the same catalogue, the same secret
store for the deployment, the same verification timeout and the same readiness policy; built twice, the two drift, and
the drift is invisible until a scan is refused by one process for a reason the other does not share. So it is built
here, once, and both callers pass the result around.

``secrets`` is an override for a caller that already has a store (the API builds one for other uses, and tests inject
one). Nothing else here is optional: a missing catalogue is a deployment fault, not a mode.
"""

from __future__ import annotations

from functools import partial

from sqlalchemy import Engine

from tracex.core.limits import Limits
from tracex.core.settings import Settings
from tracex.infrastructure.secrets.aws import AwsSecretStore
from tracex.infrastructure.secrets.store import LocalSecretStore, SecretStore
from tracex.intelligence.models.gateway import ModelGateway, create_gateway
from tracex.intelligence.models.selector import ModelSelector, ProviderProfile
from tracex.modules.model_connections.verification import is_current_ready


def secret_store(settings: Settings) -> SecretStore:
    """The deployment's secret store: the local encrypted store in development, AWS Secrets Manager otherwise."""
    if settings.environment == "development":
        return LocalSecretStore(settings.secret_store_dir, settings.require_session_secret())
    return AwsSecretStore(settings.secret_store_aws_region, settings.secret_store_aws_prefix)


def build_gateway(engine: Engine, settings: Settings, limits: Limits, *,
                  secrets: SecretStore | None = None) -> ModelGateway:
    """The gateway for this process: same catalogue, same store, same timeout, same readiness policy as the other one.

    The readiness policy reads the connection row at dispatch (``is_current_ready``), so a connection revoked after a
    scan was created is refused by whichever process is running the scan, not only by the one that created it.
    """
    store = secrets if secrets is not None else secret_store(settings)
    e2e_no_zdr = settings.e2e_allow_no_zdr and settings.environment == "development"
    return create_gateway(
        _selector(settings, e2e_no_zdr), store, limits,
        development=settings.environment == "development",
        # The requirement is off only on the development test path, and settings refuse the flag anywhere else, so
        # this cannot relax the shipped policy in a real deployment even if the flag were set there by hand.
        openrouter_requires_zdr=not e2e_no_zdr,
        verification_timeout=settings.model_verification_timeout_seconds,
        is_current_ready=partial(is_current_ready, engine),
    )


def _selector(settings: Settings, e2e_no_zdr: bool) -> ModelSelector:
    """The committed catalogue, or the free model the test flag names in place of the OpenRouter entry."""
    selector = ModelSelector.load(settings.model_profiles_path)
    if not e2e_no_zdr:
        return selector
    if "openrouter" not in selector.profiles:
        raise ValueError("TRACEX_E2E_ALLOW_NO_ZDR needs an OpenRouter entry in the catalogue to replace")
    base = next(iter(selector.profiles["openrouter"].models.values()))
    profiles = dict(selector.profiles)
    profiles["openrouter"] = ProviderProfile(models={settings.e2e_openrouter_model: base.model_copy(update={
        "openrouter_upstream": settings.e2e_openrouter_upstream,
        # The free entry keeps its own ceiling instead of the paid entry's, which was set for a different model: a
        # reasoning model on a shared pool can spend the whole of a 30-second deadline thinking and time out.
        "timeout_seconds": settings.e2e_openrouter_timeout_seconds,
        # The free endpoint costs nothing, so it is left unpriced rather than inheriting the paid entry's prices:
        # no cost is recorded for a run that was not charged, and the usage record says so instead of guessing.
        "input_cost_per_million_tokens": None,
        "output_cost_per_million_tokens": None,
    })})
    return ModelSelector(profiles)
