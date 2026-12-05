"""The 10 holdout cases the HM arm is run on in the R1 pilot (selection rule v1), written before any case ran.

    python evaluation/tools/hm_subset.py            # print the list
    python evaluation/tools/hm_subset.py --write    # write evaluation/reports/hm-subset-v1.json

Rule: take the 24 holdout cases of split v1 and group them by their label set (as the split does). Order each group by
sha256("tracex-hm-subset-v1:" + case id). Take the first QUOTA[group] cases of each group. The quotas are fixed here, in
the text of the rule, before any result exists:

    WK-001 (2 holdout cases): 2   the only weakness whose holdout cases are still blind (WK-015/WK-016 are spent)
    WK-015 (5): 2
    WK-016 (3): 1
    no label (14): 5

That is 10 cases, 5 positive and 5 negative. R (rules only, no model request) runs on all 24. Nothing here reads a
Semgrep or model result; the order depends on case ids only.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tracex_eval import express_corpus as ec
from tracex_eval import split

SALT = "tracex-hm-subset-v1:"
QUOTA = {("WK-001",): 2, ("WK-015",): 2, ("WK-016",): 1, (): 5}
OUT = Path(__file__).resolve().parents[1] / "reports" / "hm-subset-v1.json"


def select() -> dict:
    cases = {c["id"]: c for c in ec.load_cases()}
    sp = split.load()
    groups: dict[tuple[str, ...], list[str]] = {}
    for cid in sp["holdout"]:
        key = tuple(sorted({label["weakness_id"] for label in cases[cid]["labels"]}))
        groups.setdefault(key, []).append(cid)
    if set(groups) != set(QUOTA):
        raise SystemExit(f"the holdout has label groups the quotas do not name: {sorted(groups)}")
    chosen: list[str] = []
    for key, quota in QUOTA.items():
        ordered = sorted(groups[key], key=lambda i: hashlib.sha256((SALT + i).encode()).hexdigest())
        chosen += ordered[:quota]
    return {"rule": "evaluation/tools/hm_subset.py v1", "split_version": sp["version"], "cases_sha256": sp["cases_sha256"],
            "holdout_cases": len(sp["holdout"]), "hm_cases": sorted(chosen), "hm_positive": 5, "hm_negative": 5,
            "r_cases": sorted(sp["holdout"])}


if __name__ == "__main__":
    result = select()
    text = json.dumps(result, indent=1, sort_keys=True) + "\n"
    if "--write" in sys.argv:
        OUT.write_text(text, encoding="utf-8")
    print(text)
