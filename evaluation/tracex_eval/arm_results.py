"""Score an arm's findings on the reserve, the same way for the rules-only baseline and for any model arm (R1.4, R1.7).

A run, by whoever makes it (a model arm runs on Zeinab's or Ibrahim's side; no key travels), is one JSON file:

    {"arm": "HM", "config_digest": "<frozen configuration>", "model": "<id or none>",
     "cases": [{"id": "<reserve case id>", "status": "ok|failed", "findings": [{"weakness_id": "WK-001", "path": "...", "start": 1, "end": 1}]}]}

Every reserve case must be present. A failed case counts every label of that case as a miss (Blueprint 07, failure-inclusive).
The file carries source findings only: a file with a label, a score or a note about labels is refused, so a model arm cannot
have seen them. The output is per-weakness ``tp/fp/fn`` counts that ``gates.evaluate_half("reserve", ...)`` takes directly.

    python -m tracex_eval.arm_results rules <semgrep> <rules-dir> <out.json>   # the rules-only arm on the reserve: run it after the labels are frozen
    python -m tracex_eval.arm_results score <arm.json>                          # counts; needs the frozen reserve labels
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from tracex_eval import express_corpus as ec
from tracex_eval import reserve, reserve_labels

FORBIDDEN = {"labels", "label", "score", "expected", "ground_truth", "ambiguous"}


class ArmResultError(ValueError):
    pass


def validate(doc: Any, case_ids: list[str]) -> dict[str, dict[str, Any]]:
    if not isinstance(doc, dict) or not doc.get("arm") or not doc.get("config_digest"):
        raise ArmResultError("an arm result names the arm and its frozen configuration digest")
    if FORBIDDEN & set(doc):
        raise ArmResultError("an arm result carries findings only")
    by: dict[str, dict[str, Any]] = {}
    for c in doc.get("cases", []):
        if FORBIDDEN & set(c) or c.get("status") not in ("ok", "failed") or c.get("id") in by:
            raise ArmResultError(f"bad or repeated case entry {c.get('id')!r}")
        for f in c.get("findings", []):
            if f.get("weakness_id") not in ec.WEAKNESSES or not isinstance(f.get("path"), str) \
                    or not isinstance(f.get("start"), int) or not isinstance(f.get("end"), int) or f["end"] < f["start"]:
                raise ArmResultError(f"{c['id']}: bad finding {f!r}")
        by[c["id"]] = c
    missing, extra = sorted(set(case_ids) - set(by)), sorted(set(by) - set(case_ids))
    if missing or extra:
        raise ArmResultError(f"the result must cover exactly the reserve cases (missing {len(missing)}, unknown {len(extra)})")
    return by


def score(doc: Any, cases: list[dict[str, Any]]) -> dict[str, Any]:
    by = validate(doc, [c["id"] for c in cases])
    per_case = [ec.score_case(c, by[c["id"]]["findings"]) if by[c["id"]]["status"] == "ok" else ec.failed_case_score(c) for c in cases]
    summary = ec.summarise(per_case)
    return {"arm": doc["arm"], "config_digest": doc["config_digest"], "cases": len(cases),
            "cases_failed": sum(by[c["id"]]["status"] != "ok" for c in cases),
            "counts": {w: {k: summary[w][k] for k in ("tp", "fp", "fn")} for w in ec.WEAKNESSES},
            "by_weakness": summary}


def rules_arm(semgrep: str, rules: Path, config_digest: str) -> dict[str, Any]:
    """Run the rules on the reserve sources (network-free, no labels read). Writes findings only."""
    out = []
    for c in reserve.load()["cases"]:
        found, err = ec.scan(semgrep, rules, reserve.SOURCES / c["id"])
        out.append({"id": c["id"], "status": "failed" if err else "ok", "findings": [] if err else found})
    return {"arm": "R", "config_digest": config_digest, "model": "none", "cases": out}


if __name__ == "__main__":
    if sys.argv[1:2] == ["rules"] and len(sys.argv) == 5:
        Path(sys.argv[4]).write_text(json.dumps(rules_arm(sys.argv[2], Path(sys.argv[3]), "rules-only"), indent=1) + "\n")
    elif sys.argv[1:2] == ["score"] and len(sys.argv) == 3:
        print(json.dumps(score(json.loads(Path(sys.argv[2]).read_text()), reserve_labels.labelled_cases()), indent=1))
    else:
        sys.exit("usage: python -m tracex_eval.arm_results rules <semgrep> <rules-dir> <out.json> | score <arm.json>")
