"""Token buckets for login, uploads, reviews and model calls (Blueprint 06).

``PostgresRateLimiter`` is what the API uses: the counters live in the database every API process already shares,
so a second worker or a second instance sees the same buckets and no limit quietly multiplies (ADR-016, "Rate
limiter"). ``RateLimiter`` keeps the same algorithm in process memory. The application does not use it; it
stays as the reference the Postgres tests are compared against and as a cheap double for tests that are not
about limiting.
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from collections.abc import Callable
from typing import Any, Protocol

from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from tracex.core.errors import QuotaExceeded, Unavailable

log = logging.getLogger("tracex.rate_limit")

Rules = dict[str, tuple[int, float]]  # action -> (burst, refill_seconds_per_token)

KEY_MAX_LENGTH = 128
SWEEP_EVERY = 256


class Limiter(Protocol):
    def check(self, action: str, key: str) -> None: ...


def _validate(rules: Rules) -> None:
    for action, (burst, per_token) in rules.items():
        if burst < 1 or per_token <= 0:
            raise ValueError(f"rate rule {action!r} needs burst >= 1 and a positive refill time")


class RateLimiter:
    """In-process buckets. Correct for exactly one process; the application uses ``PostgresRateLimiter``."""

    def __init__(self, rules: Rules, clock: Callable[[], float] = time.monotonic) -> None:
        _validate(rules)
        self.rules = rules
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


# One statement, so two API processes cannot both read the same balance and both spend it. A first request inserts
# a full bucket minus one token. Later ones refill from the time since ``refilled_at`` (capped at the burst) and
# spend one token, but only when at least one whole token is available: the WHERE clause makes a denied call update
# nothing and return no row, which is how the caller learns it was refused. A refused call leaves ``refilled_at``
# alone, so the refill it would have earned is not lost. Row locking serialises concurrent calls for one bucket.
_SPEND = """
INSERT INTO rate_limit_buckets AS b (action, bucket_key, tokens, refilled_at)
VALUES (:action, :key, CAST(:burst AS double precision) - 1, {now})
ON CONFLICT (action, bucket_key) DO UPDATE SET
    tokens = LEAST(CAST(:burst AS double precision),
                   b.tokens + EXTRACT(EPOCH FROM ({now} - b.refilled_at)) / :per_token) - 1,
    refilled_at = {now}
WHERE LEAST(CAST(:burst AS double precision),
            b.tokens + EXTRACT(EPOCH FROM ({now} - b.refilled_at)) / :per_token) >= 1
RETURNING tokens
"""

# Rows that have been idle long enough to be full again are the same as no row, so they can go.
_SWEEP = "DELETE FROM rate_limit_buckets WHERE action = :action AND refilled_at < {now} - make_interval(secs => :full)"


class PostgresRateLimiter:
    """Token buckets in PostgreSQL, shared by every API process.

    Each check runs in its own short transaction, separate from the request's. That is deliberate: a failed
    login rolls its request transaction back, and the attempt must still count. The clock is the database's
    (``clock_timestamp()``), so processes on different hosts agree on elapsed time; ``clock`` exists so tests
    can control time. If the database cannot be reached the request is refused with 503 rather than let through
    unlimited: these buckets guard sign-in and uploads, so failing open would remove the guard exactly when
    the system is struggling.
    """

    def __init__(self, engine: Engine, rules: Rules, clock: Callable[[], float] | None = None) -> None:
        _validate(rules)
        self.engine = engine
        self.rules = rules
        self._clock = clock
        self._calls = 0
        self._lock = threading.Lock()

    def _now(self) -> tuple[str, dict[str, Any]]:
        if self._clock is None:
            return "clock_timestamp()", {}
        return "to_timestamp(:now)", {"now": self._clock()}

    @staticmethod
    def _bucket_key(key: str) -> str:
        if 0 < len(key) <= KEY_MAX_LENGTH:
            return key
        return "sha256:" + hashlib.sha256(key.encode("utf-8")).hexdigest()

    def check(self, action: str, key: str) -> None:
        burst, per_token = self.rules[action]
        now_sql, now_params = self._now()
        params = {"action": action, "key": self._bucket_key(key), "burst": burst, "per_token": per_token, **now_params}
        try:
            with self.engine.begin() as conn:
                allowed = conn.execute(text(_SPEND.format(now=now_sql)), params).first() is not None
        except SQLAlchemyError:
            log.error("rate limit store unavailable", exc_info=True)
            raise Unavailable("The service is busy; retry shortly.", code="rate_limit_unavailable") from None
        if not allowed:
            raise QuotaExceeded("Too many requests; retry later.")
        with self._lock:
            self._calls += 1
            due = self._calls % SWEEP_EVERY == 0
        if due:
            self.sweep()

    def sweep(self) -> int:
        """Delete buckets that have been idle for long enough to be full. Best effort: a failure is only logged."""
        now_sql, now_params = self._now()
        removed = 0
        try:
            with self.engine.begin() as conn:
                for action, (burst, per_token) in self.rules.items():
                    removed += conn.execute(
                        text(_SWEEP.format(now=now_sql)),
                        {"action": action, "full": burst * per_token, **now_params},
                    ).rowcount
        except SQLAlchemyError:
            log.warning("rate limit sweep failed", exc_info=True)
        return removed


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


DEFAULT_RULES: Rules = {
    "login": (10, 6.0), "register": (10, 6.0), "password_reset": (5, 12.0), "upload": (30, 2.0), "scan": (10, 6.0),
    "model_connection": (10, 6.0), "mutation": (120, 0.5),
}
