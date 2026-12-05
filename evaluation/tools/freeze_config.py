"""Freeze the configuration of the R1 pilot's holdout run and print its digest (holdout discipline rule 2).

    python evaluation/tools/freeze_config.py            # print the frozen configuration and its digest
    python evaluation/tools/freeze_config.py --write    # write evaluation/reports/holdout-config-r1-pilot.json

The digest covers file contents, not commit ids, so it can be written into the repository before the commit that carries it
exists: the backend source, the rules, the analyzer runtime and tool definitions, the agent profiles (prompts), the limits and
model profile files, the scorer and the HM subset list, plus the model, the arms and the repeat count. Documentation,
CHANGELOG and tests other than the trial runner are not part of it. A change to any covered file is a new configuration and
needs a new digest, and ``holdout_guard`` refuses a second holdout run for the same digest.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "evaluation" / "reports" / "holdout-config-r1-pilot.json"
COVERED = ("backend/src", "rules", "analyzer-runtime/runner", "analyzer-runtime/profiles", "tool-definitions", "configs",
           "evaluation/tracex_eval", "evaluation/tools/trial_score.py", "evaluation/tools/hm_subset.py",
           "evaluation/reports/hm-subset-v1.json", "evaluation/datasets/express-config-corpus/split.json",
           "evaluation/datasets/express-config-corpus/cases.json", "evaluation/datasets/express-config-corpus/thresholds.json",
           "evaluation/datasets/express-config-corpus/sources.digests.json", "backend/tests/test_pilot_trial_live.py",
           "backend/pyproject.toml")


def tree_digest(rel: str) -> str:
    base = ROOT / rel
    files = [base] if base.is_file() else sorted(p for p in base.rglob("*") if p.is_file() and "__pycache__" not in p.parts
                                               and not p.name.endswith((".pyc", ".lock")) and "egg-info" not in str(p))
    h = hashlib.sha256()
    for p in files:
        h.update(p.relative_to(ROOT).as_posix().encode() + b"\0" + hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def config() -> dict:
    doc = {
        "experiment": "r1-pilot-hm10-vs-r24-v1",
        "arms": {"HM": "10 holdout cases listed in hm-subset-v1.json, hybrid (model connection, code sharing on)",
                 "R": "all 24 holdout cases, rules only, no model request"},
        "repeats": 1, "seeds": "none (one repeat, point estimate)", "scoring": "failure-inclusive, evaluation/tools/trial_score.py",
        "model": {"provider": "openrouter", "id": "nvidia/nemotron-3-ultra-550b-a55b:free", "upstream": "Nvidia",
                  "path": "development-only no-ZDR (TRACEX_E2E_ALLOW_NO_ZDR=1); not the shipped ZDR policy",
                  "keys": "two separate free keys, 50 requests/day each; nothing paid"},
        "request_budget": "about 50 model requests (10 cases x about 5), at most 100/day",
        "covered": {rel: tree_digest(rel) for rel in COVERED},
    }
    doc["config_digest"] = hashlib.sha256(json.dumps({k: v for k, v in doc.items()}, sort_keys=True).encode()).hexdigest()
    return doc


if __name__ == "__main__":
    out = config()
    text = json.dumps(out, indent=1, sort_keys=True) + "\n"
    if "--write" in sys.argv:
        OUT.write_text(text, encoding="utf-8")
    print(text)
