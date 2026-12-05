"""Score a pilot trial results file (JSON lines from backend/tests/test_pilot_trial_live.py) on development cases.

    python evaluation/tools/trial_score.py /tmp/trial.jsonl > summary.json

Two arms are read from one hybrid run: R is the findings whose origin is `rule` (the product's static part), HM is every
finding. A case that is not `ok` (failed, no report, unmeasured, sources missing) is a miss for every label, as in
`failure-inclusive` scoring, and is counted and listed separately, so the number of unmeasured cases is always visible.
Only the weakness ids the corpus labels (`express_corpus.WEAKNESSES`) are scored; the product's other checks are ignored.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tracex_eval import express_corpus as ec


def score(rows: list[dict], arm: str) -> dict:
    cases = {c["id"]: c for c in ec.load_cases()}
    per_case, unmeasured = [], []
    for r in rows:
        c = cases[r["id"]]
        if r["status"] != "ok":
            per_case.append(ec.failed_case_score(c))
            unmeasured.append({"id": r["id"], "status": r["status"], "reason": (r.get("model_trouble") or [r.get("message") or r.get("detail")])[:2]})
            continue
        found = [f for f in r["findings"] if f["weakness_id"] in ec.WEAKNESSES and (arm == "HM" or f["origin"] == "rule")]
        per_case.append(ec.score_case(c, found))
    summary = ec.summarise(per_case)
    return {"arm": arm, "cases": len(rows), "unmeasured": len(unmeasured), "unmeasured_cases": unmeasured,
            "by_weakness": {w: summary[w] for w in ec.WEAKNESSES}}


def main() -> None:
    rows = [json.loads(line) for line in Path(sys.argv[1]).read_text().splitlines() if line.strip()]
    model_only = [f for r in rows if r["status"] == "ok" for f in r["findings"] if f["origin"] != "rule"]
    print(json.dumps({"rows": len(rows), "statuses": {s: sum(r["status"] == s for r in rows) for s in sorted({r["status"] for r in rows})},
                      "model_calls": sum(r.get("model", {}).get("calls", 0) for r in rows),
                      "charged_tokens": sum(r.get("model", {}).get("charged_tokens", 0) for r in rows),
                      "findings_not_from_rules": len(model_only), "R": score(rows, "R"), "HM": score(rows, "HM")}, indent=1))


if __name__ == "__main__":
    main()
