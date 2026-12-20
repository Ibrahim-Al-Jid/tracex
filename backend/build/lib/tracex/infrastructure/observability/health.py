"""Liveness, readiness and the two queue alerts (F2).

Liveness says the process is up and answers. It touches nothing else, so a database outage never makes an
orchestrator restart a healthy API. Readiness says the process can do its work now: it needs the database.

The alerts are read from the ``jobs`` table, not from a counter in one process, because the API and the worker are
different processes and the thing that has gone wrong is usually the one that is not answering:

* ``queue_age``: the oldest job still queued has waited longer than ``queue_age_alert_seconds`` (5 minutes).
* ``worker_heartbeat``: a leased job has not heartbeat for longer than ``heartbeat_stale_seconds`` (60 seconds).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import Connection, Engine, text

from tracex.core.limits import Limits


@dataclass(frozen=True)
class Alert:
    name: str
    value_seconds: float
    threshold_seconds: int
    detail: str


def liveness() -> dict[str, str]:
    return {"status": "ok"}


def readiness(engine: Engine) -> str | None:
    """None when this process can do its work now, or the reason it cannot. Never raises.

    The database answering is necessary and was the whole test. It is not sufficient: `audit_events` is partitioned by
    month (migration 0023), and an insert for a month with no partition fails, so a deployment whose maintenance pass
    stopped is up, answers reads, and refuses every audited request - a sign-in among them. The probe asks for the
    current month's partition too, so that state is "not ready" with the partition named rather than a working-looking
    service that fails on use (TX-039).
    """
    try:
        with engine.connect() as c:
            c.execute(text("SELECT 1"))
            partition = f"audit_events_{datetime.now(UTC):%Y_%m}"
            if c.execute(text("SELECT to_regclass(:n)"), {"n": partition}).scalar() is None:
                return f"{partition} does not exist; the maintenance pass creates it"
        return None
    except Exception as exc:  # noqa: BLE001 - any failure means not ready, and the reason belongs in the log
        return f"the database did not answer: {type(exc).__name__}"


def queue_alerts(conn: Connection, now: datetime, limits: Limits) -> list[Alert]:
    """Alerts that are firing at ``now``. Empty means both conditions are clear."""
    alerts: list[Alert] = []
    head = conn.execute(text("SELECT created_at, request_id FROM jobs WHERE state = 'queued' ORDER BY created_at LIMIT 1")).first()
    if head is not None:
        age = (now - head.created_at).total_seconds()
        if age > limits.queue_age_alert_seconds:
            # The request id of the API call that queued it, so the alert leads straight to that request's log lines.
            origin = f" (created by request {head.request_id})" if head.request_id else ""
            alerts.append(Alert("queue_age", age, limits.queue_age_alert_seconds,
                                "the oldest queued job has waited past the alert threshold" + origin))
    stalest = conn.execute(text(
        "SELECT min(COALESCE(heartbeat_at, updated_at)) FROM jobs WHERE state = 'leased'")).scalar()
    if stalest is not None:
        age = (now - stalest).total_seconds()
        if age > limits.heartbeat_stale_seconds:
            alerts.append(Alert("worker_heartbeat", age, limits.heartbeat_stale_seconds,
                                "a leased job has not sent a heartbeat within the stale threshold"))
    return alerts
