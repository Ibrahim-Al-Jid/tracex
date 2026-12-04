"""Pre-run check and access log for the holdout half (R1.4 rules of use, E7).

The holdout is scored once per frozen configuration. `check` refuses a run unless the thresholds are approved, the split
still matches the committed labels, and no earlier holdout run exists for the same configuration digest. `record` appends
one line per run to an append-only log, so the use of the holdout can be audited from the repository.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from tracex_eval import gates, split, thresholds

LOG = Path(__file__).resolve().parents[1] / "reports" / "holdout-access-log.jsonl"


class HoldoutRefused(RuntimeError):
    pass


def read_log(path: Path = LOG) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def check(config_digest: str, path: Path = LOG, gate_weaknesses: set[str] | None = None) -> None:
    """Raise `HoldoutRefused` unless this configuration may be scored on the holdout now.

    `gate_weaknesses`, when given, are the weaknesses the run would be gated on: a spent one is refused (use the reserve).
    """
    spent = gates.spent_weaknesses() & (gate_weaknesses or set())
    if spent:
        raise HoldoutRefused(f"the holdout is spent for {sorted(spent)}: gate them on the untouched reserve")
    if not config_digest:
        raise HoldoutRefused("a frozen configuration digest is required")
    try:
        thresholds.require_approved()
    except thresholds.ThresholdsNotApproved as exc:
        raise HoldoutRefused(str(exc)) from exc
    if split.load()["cases_sha256"] != split.cases_digest():
        raise HoldoutRefused("the labels changed since the split was frozen: freeze a new split version first")
    if any(row["config_digest"] == config_digest for row in read_log(path)):
        raise HoldoutRefused("this configuration was already scored on the holdout: freeze a new configuration")


def record(config_digest: str, result_digest: str, who: str, path: Path = LOG) -> dict[str, Any]:
    """Check, then append one log line. Returns the line."""
    check(config_digest, path)
    row = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "who": who, "config_digest": config_digest,
           "result_digest": result_digest, "split_version": split.load()["version"],
           "cases_sha256": split.load()["cases_sha256"]}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, sort_keys=True) + "\n")
    return row
