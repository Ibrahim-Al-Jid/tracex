"""Maintenance entrypoint: one pass, then exit. ``python -m tracex.worker.maintenance``.

Run it from a scheduler (cron, a systemd timer, the ``maintenance`` service in ``compose.yaml``). It is not a
daemon: one pass per invocation keeps the schedule visible in the platform instead of hidden in a sleep loop. A
pass purges the projects whose restore window has closed, expires the upload intents nobody finalized, and deletes
Idempotency-Key records past their retention (ADR-034).

A finished pass stamps a heartbeat file, and the container's healthcheck reads its age. The service restarts a dead
container (``restart: unless-stopped``), and the heartbeat is what separates "the container is up" from "passes are
running": without it a crash loop looks like a healthy container to ``docker compose ps``, and the alert watcher reads
the jobs table only, so it never sees a maintenance service that stopped enforcing the retention windows (ERR-44).
"""

from __future__ import annotations

import argparse
import logging
import os
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Engine

from tracex.bootstrap.storage import build_store
from tracex.core.limits import Limits, load_limits
from tracex.core.settings import Settings, get_settings
from tracex.infrastructure.database.session import make_engine
from tracex.infrastructure.observability.logging import configure_logging, install_safe_excepthooks
from tracex.modules.maintenance.service import MaintenanceReport, run_pass

#: Where a finished pass stamps its heartbeat. The compose service names it; a pass run by hand writes it beside the
#: stores, in the data directory the settings already name, so nothing depends on a path that may not exist.
HEARTBEAT_PATH_ENV = "TRACEX_MAINTENANCE_HEARTBEAT"
HEARTBEAT_FILENAME = "maintenance-heartbeat"


def heartbeat_path(settings: Settings) -> Path:
    """The heartbeat file's path: configured, or beside the stores in the data directory the settings already name."""
    configured = os.environ.get(HEARTBEAT_PATH_ENV)
    if configured:
        return Path(configured)
    return Path(settings.object_store_dir).parent / HEARTBEAT_FILENAME


def write_heartbeat(path: Path, now: datetime) -> bool:
    """Stamp that a pass finished, and say whether the stamp was written.

    The healthcheck in ``compose.yaml`` reads this file's age (ERR-44). A directory that cannot be created or written
    is logged and the pass continues: the heartbeat is how a crash loop becomes visible, and it must not be the reason
    a pass that has already done its work exits non-zero. A container that cannot write it reads as unhealthy, which is
    the signal, not a second failure.
    """
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(now.isoformat(), encoding="utf-8")
        return True
    except OSError:
        logging.getLogger("tracex.maintenance").warning(
            "maintenance heartbeat could not be written", extra={"fields": {"path": str(path)}})
        return False


def build_engine(settings: Settings) -> Engine:
    """The engine this pass runs on: the shared builder, with the process's own statement bounds (ADR-035).

    The pass builds its own engine instead of sharing the API's, so it has to pass both bounds itself. Without them an
    operator's ``TRACEX_STATEMENT_TIMEOUT_MS`` would apply everywhere except here, which is how this entrypoint was
    left out when the bounds were added.
    """
    return make_engine(
        settings.database_url,
        statement_timeout_ms=settings.statement_timeout_ms,
        idle_in_transaction_timeout_ms=settings.idle_in_transaction_timeout_ms,
    )


def main() -> None:
    install_safe_excepthooks()  # a crash before logging is configured must not print an unscrubbed traceback
    parser = argparse.ArgumentParser(description="One maintenance pass: purge, expire intents, expire idempotency keys.")
    parser.add_argument("--limit", type=int, default=50, help="maximum projects per pass (default 50)")
    parser.add_argument("--intent-limit", type=int, default=200, help="maximum upload intents per pass (default 200)")
    parser.add_argument("--key-limit", type=int, default=1000, help="maximum idempotency records per pass (default 1000)")
    args = parser.parse_args()

    settings: Settings = get_settings()
    configure_logging(settings.log_level)
    engine = build_engine(settings)
    store = build_store(settings)
    limits: Limits = load_limits()
    started = datetime.now(UTC)
    report: MaintenanceReport = run_pass(
        engine,
        store,
        limits,
        started,
        project_limit=args.limit,
        intent_limit=args.intent_limit,
        key_limit=args.key_limit,
    )
    logging.getLogger("tracex.maintenance").info(
        "maintenance pass: %d projects, %d rows, %d object versions, %d intents, %d intent object versions, "
        "%d idempotency records, %d expired cache entries",
        report.projects,
        report.rows,
        report.objects,
        report.intents_expired,
        report.intent_objects,
        report.idempotency_records,
        report.cache_entries,
    )
    write_heartbeat(heartbeat_path(settings), datetime.now(UTC))


if __name__ == "__main__":
    main()
