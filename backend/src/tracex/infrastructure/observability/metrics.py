"""Minimal in-process counters/histogram sums. Labels must be low-cardinality (no IDs).

A label is a name and a short token. It can never carry a key, a prompt or source text (Blueprint 08):
label names that say so are refused, and a label value has to be a short run of identifier characters,
so free text cannot be put in one by accident.
"""

from __future__ import annotations

import math
import re
import threading
from collections import defaultdict, deque

_lock = threading.Lock()
_counters: dict[tuple[str, tuple[tuple[str, str], ...]], float] = defaultdict(float)

FORBIDDEN_LABELS = {"project_id", "account_id", "run_id", "request_id", "user", "path"}
#: Label names that would carry private content. ``code`` is left out on purpose: a reason code is a label.
SENSITIVE_LABELS = re.compile(
    r"(^|_)(secret|password|token|api_?key|authorization|cookie|prompt|snippet|source|raw|content|message|file)s?(_|$)", re.I)
NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
LABEL_VALUE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")


def inc(name: str, value: float = 1.0, **labels: str) -> None:
    _check(name, labels)
    with _lock:
        _counters[(name, tuple(sorted(labels.items())))] += value


#: Most recent samples kept per histogram series. Bounded so a long-running process cannot grow without limit;
#: p50 and p95 are therefore over the recent window, not over all time.
SAMPLE_WINDOW = 1000
_samples: dict[tuple[str, tuple[tuple[str, str], ...]], deque[float]] = defaultdict(lambda: deque(maxlen=SAMPLE_WINDOW))


def _check(name: str, labels: dict[str, str]) -> None:
    bad = FORBIDDEN_LABELS & set(labels)
    if bad:
        raise ValueError(f"high-cardinality metric labels are not allowed: {sorted(bad)}")
    if not NAME.fullmatch(name) or any(not NAME.fullmatch(k) for k in labels):
        raise ValueError("metric and label names are lower-case identifiers")
    private = sorted(k for k in labels if SENSITIVE_LABELS.search(k))
    if private:
        raise ValueError(f"metric labels must not carry private content: {private}")
    if any(not isinstance(v, str) or not LABEL_VALUE.fullmatch(v) for v in labels.values()):
        raise ValueError("a metric label value is a short token of letters, digits and _ . : -")


def observe(name: str, value: float, **labels: str) -> None:
    """Record one measurement (a duration, a queue age, a token count). Same label rules as ``inc``."""
    _check(name, labels)
    key = (name, tuple(sorted(labels.items())))
    with _lock:
        _samples[key].append(float(value))
        _counters[(name + "_count", key[1])] += 1.0
        _counters[(name + "_sum", key[1])] += float(value)


def percentile(name: str, q: float, **labels: str) -> float | None:
    """Nearest-rank percentile (0 < q <= 100) over the recent window of one series, or None with no samples."""
    if not 0 < q <= 100:
        raise ValueError("q is a percentile between 0 (exclusive) and 100")
    with _lock:
        data = sorted(_samples.get((name, tuple(sorted(labels.items()))), ()))
    if not data:
        return None
    rank = max(1, math.ceil(q * len(data) / 100))
    return data[min(rank, len(data)) - 1]


def snapshot() -> dict[str, float]:
    with _lock:
        out = {
            name + ("{" + ",".join(f'{k}="{v}"' for k, v in labels) + "}" if labels else ""): val
            for (name, labels), val in sorted(_counters.items())
        }
        series = {k: sorted(v) for k, v in _samples.items() if v}
    for (name, labels), data in sorted(series.items()):
        suffix = "{" + ",".join(f'{k}="{v}"' for k, v in labels) + "}" if labels else ""
        for q in (50, 95):
            rank = max(1, math.ceil(q * len(data) / 100))
            out[f"{name}_p{q}{suffix}"] = data[rank - 1]
    return out


def reset() -> None:
    with _lock:
        _counters.clear()
        _samples.clear()
