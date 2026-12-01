"""Minimal in-process counters/histogram sums. Labels must be low-cardinality (no IDs)."""

from __future__ import annotations

import threading
from collections import defaultdict

_lock = threading.Lock()
_counters: dict[tuple[str, tuple[tuple[str, str], ...]], float] = defaultdict(float)

FORBIDDEN_LABELS = {"project_id", "account_id", "run_id", "request_id", "user", "path"}


def inc(name: str, value: float = 1.0, **labels: str) -> None:
    bad = FORBIDDEN_LABELS & set(labels)
    if bad:
        raise ValueError(f"high-cardinality metric labels are not allowed: {sorted(bad)}")
    with _lock:
        _counters[(name, tuple(sorted(labels.items())))] += value


def snapshot() -> dict[str, float]:
    with _lock:
        return {
            name + ("{" + ",".join(f'{k}="{v}"' for k, v in labels) + "}" if labels else ""): val
            for (name, labels), val in sorted(_counters.items())
        }


def reset() -> None:
    with _lock:
        _counters.clear()
