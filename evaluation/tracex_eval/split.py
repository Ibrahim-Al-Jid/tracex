"""Frozen development / holdout split of the Express configuration corpus (R1.4).

The split is made once, committed in ``datasets/express-config-corpus/split.json`` and checked by tests, so nothing can
move a case between the halves after results are known. It is outcome-blind: it reads the labels (which weaknesses a
case holds) and each case id, never a Semgrep result.

Rule (version 1): group the cases by the set of weakness ids they are labelled with (cases with no label form one
group). Inside a group, order the cases by ``sha256("tracex-express-split-v1:" + id)``. The first
``floor(HOLDOUT_SHARE * size)`` of each group of two or more go to the holdout and the rest to development, so every
weakness that has several labelled cases is present on both sides, and a one-case group stays in development.

Use: development cases may be read, scored and used to tune. Holdout cases are scored once per frozen configuration and
are never used to choose a rule change, a prompt or a threshold.
"""

from __future__ import annotations

import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Any

from tracex_eval import express_corpus as ec

SPLIT = ec.ROOT / "split.json"
VERSION = 1
SALT = "tracex-express-split-v1:"
HOLDOUT_SHARE = 0.3


def cases_digest() -> str:
    """Digest of the committed labels: a change to any case or label invalidates the split."""
    return hashlib.sha256(ec.CASES.read_bytes()).hexdigest()


def _order(case_id: str) -> str:
    return hashlib.sha256((SALT + case_id).encode()).hexdigest()


def assign(cases: list[dict[str, Any]]) -> dict[str, str]:
    groups: dict[tuple[str, ...], list[str]] = {}
    for c in cases:
        groups.setdefault(tuple(sorted({x["weakness_id"] for x in c.get("labels", [])})), []).append(c["id"])
    out: dict[str, str] = {}
    for ids in groups.values():
        ids.sort(key=_order)
        held = math.floor(HOLDOUT_SHARE * len(ids)) if len(ids) >= 2 else 0
        for i, case_id in enumerate(ids):
            out[case_id] = "holdout" if i < held else "development"
    return out


def freeze() -> dict[str, Any]:
    cases = ec.load_cases()
    parts = assign(cases)
    return {"version": VERSION, "rule": "see tracex_eval/split.py", "cases_sha256": cases_digest(),
            "development": sorted(i for i, p in parts.items() if p == "development"),
            "holdout": sorted(i for i, p in parts.items() if p == "holdout")}


def load() -> dict[str, Any]:
    return json.loads(SPLIT.read_text(encoding="utf-8"))


def summarise_by_split(report: dict[str, Any], split: dict[str, Any]) -> dict[str, Any]:
    """Re-aggregate an archived run's per-case scores for each half. Nothing is re-run."""
    by_id = {r["id"]: r for r in report["results"]}
    out: dict[str, Any] = {}
    for part in ("development", "holdout"):
        # failure-inclusive: a case that was not scanned counts every label as a miss
        cases_by_id = {c["id"]: c for c in ec.load_cases()}
        scored = [by_id[i]["score"] if by_id[i]["status"] == "ok" else ec.failed_case_score(cases_by_id[i])
                  for i in split[part]]
        counts = {w: sum(len([x for x in ec_case["labels"] if x["weakness_id"] == w])
                         for ec_case in ec.load_cases() if ec_case["id"] in set(split[part])) for w in ec.WEAKNESSES}
        out[part] = {"cases": len(split[part]), "cases_scanned": sum(by_id[i]["status"] == "ok" for i in split[part]), "labels": counts,
                     "by_weakness": ec.summarise(scored)}
    return out


def main() -> None:
    if sys.argv[1:2] == ["freeze"]:
        SPLIT.write_text(json.dumps(freeze(), indent=1) + "\n", encoding="utf-8")
    elif sys.argv[1:2] == ["baseline"] and len(sys.argv) == 4:
        report = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
        doc = {"source_report": Path(sys.argv[2]).name, "tool": "semgrep 1.187.0, TraceX rules only, no model",
               "split_version": VERSION, **summarise_by_split(report, load())}
        Path(sys.argv[3]).write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    else:
        raise SystemExit("usage: python -m tracex_eval.split freeze | baseline <report.json> <out.json>")


if __name__ == "__main__":
    main()
