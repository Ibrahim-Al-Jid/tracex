"""The alert check and the alert watcher: ``python -m tracex.worker.alerts [--watch]``.

Without ``--watch`` it is one check, for a scheduler or a person: exit code 0 when both conditions are clear, 1 when either
is firing (queue age over ``queue_age_alert_seconds``, a leased job whose heartbeat is older than
``heartbeat_stale_seconds``). Each firing alert is one JSON line on stdout.

With ``--watch`` it is the scheduled path the compose stack runs (the ``alerts`` service): a check every
``TRACEX_ALERT_INTERVAL_SECONDS`` (60), and one JSON line only when an alert starts firing, is still firing after
``TRACEX_ALERT_REPEAT_SECONDS`` (900), or clears. The same events go to ``TRACEX_ALERT_WEBHOOK_URL`` when it is set.
A failed check (the database is down) is logged and tried again; the watcher does not exit. It reads the ``jobs``
table only, so it works whether or not the API or a worker is up.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from datetime import UTC, datetime

from sqlalchemy import Engine

from tracex.core.limits import load_limits
from tracex.core.settings import get_settings
from tracex.infrastructure.database.session import make_engine
from tracex.infrastructure.observability.alerting import AlertEvent, Tracker, send_webhook, webhook_url_problem
from tracex.infrastructure.observability.health import queue_alerts
from tracex.infrastructure.observability.logging import configure_logging

log = logging.getLogger("tracex.alerts")


def _engine() -> Engine:
    settings = get_settings()
    return make_engine(settings.database_url, statement_timeout_ms=settings.statement_timeout_ms,
                       idle_in_transaction_timeout_ms=settings.idle_in_transaction_timeout_ms)


def check_once(engine: Engine) -> int:
    with engine.connect() as conn:
        firing = queue_alerts(conn, datetime.now(UTC), load_limits())
    for a in firing:
        print(json.dumps({"alert": a.name, "value_seconds": round(a.value_seconds, 1),
                          "threshold_seconds": a.threshold_seconds, "detail": a.detail}))
    return 1 if firing else 0


def emit(event: AlertEvent, webhook: str) -> None:
    print(json.dumps(event.as_dict()), flush=True)
    if webhook:
        send_webhook(webhook, event)


def watch_pass(engine: Engine, tracker: Tracker, webhook: str, now: datetime | None = None) -> list[AlertEvent]:
    """One pass of the watcher. A database error is logged and gives no events, so the next pass tries again."""
    when = now or datetime.now(UTC)
    try:
        with engine.connect() as conn:
            firing = queue_alerts(conn, when, load_limits())
    except Exception as exc:  # noqa: BLE001 - a down database must not stop the thing that reports queue trouble
        log.warning("alert check failed: %s", type(exc).__name__)
        return []
    events = tracker.update(firing, when)
    for e in events:
        emit(e, webhook)
    return events


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the queue alerts once, or keep watching them.")
    parser.add_argument("--watch", action="store_true", help="keep running and announce changes (what compose runs)")
    args = parser.parse_args(argv)
    settings = get_settings()
    engine = _engine()
    if not args.watch:
        return check_once(engine)
    configure_logging()
    webhook = settings.alert_webhook_url.get_secret_value()
    if webhook and (problem := webhook_url_problem(webhook)):
        log.error("TRACEX_ALERT_WEBHOOK_URL is %s; alerts go to the log only", problem)
        webhook = ""
    tracker = Tracker(repeat_seconds=settings.alert_repeat_seconds)
    log.info("alert watcher started: every %ds, repeat %ds, webhook %s", settings.alert_interval_seconds,
             settings.alert_repeat_seconds, "on" if webhook else "off")
    while True:
        watch_pass(engine, tracker, webhook)
        time.sleep(settings.alert_interval_seconds)


if __name__ == "__main__":
    sys.exit(main())
