# REFERENCE SPIKE, not finished R1 work: deliberately minimal; R1 replaces or extends it. See docs/foundation/r1-boundary.md
"""Worker entrypoint: claim one job at a time, run the pipeline, repeat. ``python -m tracex.worker.main``."""

from __future__ import annotations

import logging
import socket
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

from sqlalchemy import Engine

from tracex.core.limits import Limits, load_limits
from tracex.core.settings import Settings, get_settings
from tracex.infrastructure.database.session import make_engine
from tracex.infrastructure.jobs import leases
from tracex.infrastructure.observability.logging import configure_logging, install_safe_excepthooks
from tracex.infrastructure.secrets.aws import AwsSecretStore
from tracex.infrastructure.secrets.store import LocalSecretStore
from tracex.infrastructure.storage.objects import LocalObjectStore, ObjectStore
from tracex.intelligence.models.gateway import ModelGateway, create_gateway
from tracex.intelligence.models.selector import ModelSelector
from tracex.intelligence.orchestration import seam
from tracex.intelligence.tools.registry import load_registry
from tracex.modules.model_connections.verification import is_current_ready
from tracex.modules.reviews import pipeline
from tracex.modules.reviews.analysis import SpecialistSeam

log = logging.getLogger("tracex.worker")


class SeamFactory:
    """The per-run seam the pipeline dispatches model work with (D3/D4/D5).

    One factory per worker process, one seam per claimed job: the connection is the run's own, pinned when the scan
    was created, so it can only be resolved once the job exists. A run that pinned none gets ``None`` and the pipeline
    keeps its deterministic-only behaviour with ``model_not_configured``.
    """

    def __init__(self, engine: Engine, gateway: ModelGateway, settings: Settings) -> None:
        self.engine = engine
        self.gateway = gateway
        self.settings = settings

    def __call__(self, job: leases.ClaimedJob) -> SpecialistSeam | None:
        return seam.seam_for_run(self.engine, self.gateway, job.project_id, job.run_id)


def build_gateway(engine: Engine, settings: Settings, limits: Limits) -> ModelGateway:
    """The gateway the worker dispatches through, built like the API's: same catalogue, same store, same policy.

    The readiness policy is the API's own (``is_current_ready``), so a connection revoked while a scan is running is
    refused by the worker too instead of being remembered as ready from the moment the scan was created.
    """
    secret = settings.require_session_secret()
    development = settings.environment == "development"
    secrets = (LocalSecretStore(settings.secret_store_dir, secret) if development else
               AwsSecretStore(settings.secret_store_aws_region, settings.secret_store_aws_prefix))
    return create_gateway(ModelSelector.load(settings.model_profiles_path), secrets, limits, development=development,
                          verification_timeout=settings.model_verification_timeout_seconds,
                          is_current_ready=partial(is_current_ready, engine))


def run_once(engine: Engine, settings: Settings, limits: Limits, store: ObjectStore, worker_id: str,
             now: Callable[[], datetime] = lambda: datetime.now(UTC),
             specialists: SpecialistSeam | None = None,
             seam_for: Callable[[leases.ClaimedJob], SpecialistSeam | None] | None = None) -> str | None:
    """Process at most one job. Returns the final run state, or None when the queue is empty.

    A job that has used every attempt it is allowed is closed here, in the claim's transaction, and answers None too:
    it produced no run state because nothing ran it.
    """
    if settings.analyzer_tool_root is None:
        raise RuntimeError("TRACEX_ANALYZER_TOOL_ROOT is required to run the worker")
    with engine.begin() as conn:
        claimed = leases.claim_next(conn, worker_id, now(), limits.lease_seconds)
        if isinstance(claimed, leases.Exhausted):
            pipeline.abandon(conn, claimed, now())
            return None
    job = claimed
    if job is None:
        return None
    # The lease is short on purpose (a crashed worker must not hold a job). A long run therefore has to keep
    # renewing it, or another worker legitimately reclaims the job and runs it twice.
    stop = threading.Event()

    def beat() -> None:
        while not stop.wait(max(1.0, limits.lease_seconds / 3)):
            try:
                with engine.begin() as c:
                    leases.heartbeat(c, job, now(), limits.lease_seconds)
            except Exception:  # noqa: BLE001 - a lost lease is reported by the pipeline, not here
                log.warning("heartbeat lost for job %s", job.job_id, exc_info=True)
                return

    beat_thread = threading.Thread(target=beat, name="lease-heartbeat", daemon=True)
    beat_thread.start()
    try:
        return pipeline.process_job(engine, job, store, load_registry(), limits, Path(settings.analyzer_tool_root), now(),
                                    specialists=specialists, seam_for=seam_for)
    finally:
        stop.set()
        beat_thread.join(timeout=5.0)


def main() -> None:
    install_safe_excepthooks()  # a crash before logging is configured must not print an unscrubbed traceback
    settings = get_settings()
    configure_logging(settings.log_level)
    engine = make_engine(settings.database_url)
    store = LocalObjectStore(settings.object_store_dir)
    limits, worker_id = load_limits(), f"{socket.gethostname()}"
    # The model layer is wired here, once: every scan this worker runs dispatches through its own pinned connection.
    seam_for = SeamFactory(engine, build_gateway(engine, settings, limits), settings)
    while True:
        try:
            if run_once(engine, settings, limits, store, worker_id, seam_for=seam_for) is None:
                time.sleep(2.0)
        except Exception:  # noqa: BLE001
            log.error("worker iteration failed", exc_info=True)
            time.sleep(5.0)


if __name__ == "__main__":
    main()
