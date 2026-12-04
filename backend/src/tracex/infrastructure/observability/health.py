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
from datetime import datetime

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


def readiness(engine: Engine) -> bool:
    """True when the database answers a trivial query. Never raises; the caller turns False into a 503."""
    try:
        with engine.connect() as c:
            c.execute(text("SELECT 1"))
        return True
    except Exception:  # noqa: BLE001 - any failure means not ready, and the reason belongs in the log, not the probe
        return False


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
