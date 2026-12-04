"""Alert delivery for the two queue alerts (F2): what changed, and where it is sent.

``health.queue_alerts`` says what is firing now. A watcher that printed that every minute would repeat the same line
for as long as a queue stayed stuck, and a pager built on it would repeat too. ``Tracker`` turns the stream into events:

* ``firing``: an alert that was not firing a pass ago, or that is still firing after ``repeat_seconds`` (a reminder);
* ``cleared``: an alert that was firing and is not any more.

The chosen path is the container log, which always works and costs nothing: every event is one JSON line on stdout, which
``docker compose logs alerts`` shows and any log shipper can match on. A webhook is an optional second path, off unless
``TRACEX_ALERT_WEBHOOK_URL`` is set. It gets the same event as JSON, with a ``text`` field that chat webhooks (Slack,
Mattermost) display. The URL is a secret (it is the credential for the channel), so it is a ``SecretStr`` and never logged.
A webhook that fails is logged by status and does not stop the watcher. No paid pager is assumed or required.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import urlsplit

from tracex.infrastructure.observability.health import Alert

log = logging.getLogger("tracex.alerts")


@dataclass(frozen=True)
class AlertEvent:
    alert: str
    state: str  # "firing" or "cleared"
    value_seconds: float | None
    threshold_seconds: int | None
    detail: str

    def as_dict(self) -> dict[str, object]:
        return {"alert": self.alert, "state": self.state,
                "value_seconds": None if self.value_seconds is None else round(self.value_seconds, 1),
                "threshold_seconds": self.threshold_seconds, "detail": self.detail}

    def text(self) -> str:
        if self.state == "cleared":
            return f"TraceX alert cleared: {self.alert}"
        return f"TraceX alert firing: {self.alert}, {self.detail} ({round(self.value_seconds or 0)}s, threshold {self.threshold_seconds}s)"


@dataclass
class Tracker:
    repeat_seconds: int = 900
    _since: dict[str, datetime] = field(default_factory=dict)  # alert name -> when it was last announced as firing

    def update(self, firing: list[Alert], now: datetime) -> list[AlertEvent]:
        events: list[AlertEvent] = []
        names = {a.name for a in firing}
        for a in firing:
            last = self._since.get(a.name)
            if last is None or (now - last).total_seconds() >= self.repeat_seconds:
                self._since[a.name] = now
                events.append(AlertEvent(a.name, "firing", a.value_seconds, a.threshold_seconds, a.detail))
        for name in sorted(set(self._since) - names):
            del self._since[name]
            events.append(AlertEvent(name, "cleared", None, None, "the condition is clear"))
        return events


def webhook_url_problem(url: str) -> str | None:
    """Why a webhook URL is refused, or None. https only; plain http is allowed for a local receiver only."""
    parts = urlsplit(url)
    if not parts.hostname:
        return "not a URL"
    if parts.scheme == "https":
        return None
    if parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1", "::1"):
        return None
    return "must be https (http only for localhost)"


def send_webhook(url: str, event: AlertEvent, timeout: float = 5.0) -> bool:
    """POST the event. True on a 2xx answer. Never raises and never logs the URL."""
    body = json.dumps({**event.as_dict(), "text": event.text()}).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": "application/json"})  # noqa: S310 - scheme checked by webhook_url_problem
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            return bool(200 <= resp.status < 300)
    except urllib.error.HTTPError as exc:
        log.warning("alert webhook answered %s", exc.code)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        log.warning("alert webhook failed: %s", type(exc).__name__)
    return False
