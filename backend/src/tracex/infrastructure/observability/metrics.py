"""Minimal in-process counters/histogram sums. Labels must be low-cardinality (no IDs).

A label is a name and a short token. It can never carry a key, a prompt or source text (Blueprint 08):
label names that say so are refused, and a label value has to be a short run of identifier characters,
so free text cannot be put in one by accident.
"""

from __future__ import annotations

import re
import threading
from collections import defaultdict

_lock = threading.Lock()
_counters: dict[tuple[str, tuple[tuple[str, str], ...]], float] = defaultdict(float)

FORBIDDEN_LABELS = {"project_id", "account_id", "run_id", "request_id", "user", "path"}
#: Label names that would carry private content. ``code`` is left out on purpose: a reason code is a label.
SENSITIVE_LABELS = re.compile(
    r"(^|_)(secret|password|token|api_?key|authorization|cookie|prompt|snippet|source|raw|content|message|file)s?(_|$)", re.I)
NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
LABEL_VALUE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")


def inc(name: str, value: float = 1.0, **labels: str) -> None:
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
