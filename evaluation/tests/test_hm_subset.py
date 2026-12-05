import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import hm_subset
from tracex_eval import express_corpus as ec


def test_the_committed_subset_is_what_the_rule_produces_and_is_five_and_five() -> None:
    got = hm_subset.select()
    assert json.loads(hm_subset.OUT.read_text()) == got
    cases = {c["id"]: c for c in ec.load_cases()}
    assert len(got["hm_cases"]) == 10 and set(got["hm_cases"]) <= set(got["r_cases"]) and len(got["r_cases"]) == 24
    assert sum(1 for i in got["hm_cases"] if cases[i]["labels"]) == 5
    assert all(i in got["hm_cases"] for i in got["r_cases"] if {x["weakness_id"] for x in cases[i]["labels"]} == {"WK-001"})
