# REFERENCE SPIKE, not finished R1 work: deliberately minimal; R1 replaces or extends it. See docs/foundation/r1-boundary.md
"""Purge entrypoint: one pass over deleted projects, then exit. ``python -m tracex.worker.purge``.

Run it from a scheduler (cron, a systemd timer, a compose ``run`` command). It is not a daemon: one pass
per invocation keeps the schedule visible in the platform instead of hidden in a sleep loop.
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
from tracex.infrastructure.storage.objects import LocalObjectStore, ObjectStore
from tracex.modules.projects.purge import purge_due_projects


def run_pass(engine: Engine, store: ObjectStore, limits: Limits, now: datetime, *, limit: int = 50) -> tuple[int, int, int]:
    """Purge every due project. Returns (projects, rows, object versions) removed."""
    reports = purge_due_projects(engine, store, limits, now, limit=limit)
    return (
        len(reports),
        sum(report.rows_removed for report in reports),
        sum(report.objects_removed for report in reports),
    )


def main() -> None:
    install_safe_excepthooks()  # a crash before logging is configured must not print an unscrubbed traceback
    parser = argparse.ArgumentParser(description="Purge projects whose delete request has passed its grace period.")
    parser.add_argument("--limit", type=int, default=50, help="maximum projects per pass (default 50)")
    args = parser.parse_args()

    settings: Settings = get_settings()
    configure_logging(settings.log_level)
    engine = make_engine(
        settings.database_url,
        statement_timeout_ms=settings.statement_timeout_ms,
        idle_in_transaction_timeout_ms=settings.idle_in_transaction_timeout_ms,
    )
    store = LocalObjectStore(Path(settings.object_store_dir))
    projects, rows, objects = run_pass(engine, store, load_limits(), datetime.now(UTC), limit=args.limit)
    logging.getLogger("tracex.purge").info(
        "purge pass finished: %d projects, %d rows, %d object versions", projects, rows, objects
    )


if __name__ == "__main__":
    main()
