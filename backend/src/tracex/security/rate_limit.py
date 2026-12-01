"""In-process token buckets for login, uploads, reviews and model calls (Blueprint 06).

Single-process only; a shared limiter is a deployment concern recorded in docs/foundation/known-gaps.md.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

from tracex.core.errors import QuotaExceeded


class RateLimiter:
    def __init__(self, rules: dict[str, tuple[int, float]], clock: Callable[[], float] = time.monotonic) -> None:
        self.rules = rules  # action -> (burst, refill_seconds_per_token)
        self._clock = clock
        self._buckets: dict[tuple[str, str], tuple[float, float]] = {}
        self._lock = threading.Lock()

    def check(self, action: str, key: str) -> None:
        burst, per_token = self.rules[action]
        now = self._clock()
        with self._lock:
            tokens, last = self._buckets.get((action, key), (float(burst), now))
            tokens = min(float(burst), tokens + (now - last) / per_token)
            if tokens < 1.0:
                self._buckets[(action, key)] = (tokens, now)
                raise QuotaExceeded("Too many requests; retry later.")
            self._buckets[(action, key)] = (tokens - 1.0, now)


def client_key(request: Any) -> str:
    """Key pre-session buckets on the caller, not on the proxy.

    nginx overwrites ``X-Forwarded-For`` with ``$remote_addr`` (apps/web/nginx.conf), so the first entry is the
    real client. Without the header (direct access, tests) the socket peer is the client.
    """
    forwarded = str(request.headers.get("x-forwarded-for", "") or "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    host = getattr(request.client, "host", None)
    return str(host) if host else "unknown"


DEFAULT_RULES: dict[str, tuple[int, float]] = {
    "login": (10, 6.0), "register": (10, 6.0), "password_reset": (5, 12.0), "upload": (30, 2.0), "scan": (10, 6.0),
    "model_connection": (10, 6.0), "mutation": (120, 0.5),
}
