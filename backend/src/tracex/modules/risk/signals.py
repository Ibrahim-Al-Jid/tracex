"""Exploit signals from the pinned snapshot (CISA KEV, FIRST EPSS). Offline: nothing here touches the network.

The data file is built by `scripts/exploit_signals.py build` for exactly the CVEs of the pinned advisory snapshot. A finding
looks its signal up by the CVE aliases of its advisory. No CVE alias, or a CVE the snapshot has no entry for, gives no
signal, and the policy treats "no signal" as "unknown", never as "not exploited".
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from tracex.core.limits import repo_root

DEFAULT_PATH = repo_root() / "knowledge" / "advisories" / "exploit-signals" / "SIGNALS.json"


@dataclass(frozen=True)
class Signal:
    kev: bool
    epss: float | None
    cves: tuple[str, ...]  # the CVEs that produced the strongest signal
    source: str  # human readable, e.g. "CISA KEV 2026.11.30, EPSS 2026-12-02"


@lru_cache(maxsize=4)
def _load(path: str) -> dict[str, Any]:
    return json.loads(Path(path).read_text())  # type: ignore[no-any-return]


def lookup(aliases: list[str] | tuple[str, ...], path: Path | None = None) -> Signal | None:
    """Strongest signal over the CVE aliases: KEV wins, then the highest EPSS. None when nothing is known."""
    doc = _load(str(path or DEFAULT_PATH))
    found = [(cve, doc["entries"][cve]) for cve in sorted({a for a in aliases if a.startswith("CVE-")}) if cve in doc["entries"]]
    if not found:
        return None
    kev = [cve for cve, e in found if e.get("kev")]
    scored = [(e["epss"], cve) for cve, e in found if "epss" in e]
    top = max(scored) if scored else None
    src = f"CISA KEV {doc['kev_catalog_version']}, EPSS {doc['epss_date']}"
    return Signal(kev=bool(kev), epss=top[0] if top else None, cves=tuple(kev) if kev else ((top[1],) if top else ()), source=src)
