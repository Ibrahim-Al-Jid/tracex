# REFERENCE SPIKE, not finished R1 work: deliberately minimal; R1 replaces or extends it. See docs/foundation/r1-boundary.md
"""Maintenance entrypoint: one pass, then exit. ``python -m tracex.worker.maintenance``.

Run it from a scheduler (cron, a systemd timer, the ``maintenance`` service in ``compose.yaml``). It is not a
daemon: one pass per invocation keeps the schedule visible in the platform instead of hidden in a sleep loop. A
pass purges the projects whose restore window has closed, expires the upload intents nobody finalized, and deletes
Idempotency-Key records past their retention (ADR-034).
"""

from __future__ import annotations

import argparse
import logging
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Engine

from tracex.core.limits import Limits, load_limits
from tracex.core.settings import Settings, get_settings
from tracex.infrastructure.database.session import make_engine
from tracex.infrastructure.observability.logging import configure_logging, install_safe_excepthooks
from tracex.infrastructure.storage.objects import LocalObjectStore
from tracex.modules.maintenance.service import MaintenanceReport, run_pass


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
    store = LocalObjectStore(Path(settings.object_store_dir))
    limits: Limits = load_limits()
    report: MaintenanceReport = run_pass(
        engine,
        store,
        limits,
        datetime.now(UTC),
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


if __name__ == "__main__":
    main()
