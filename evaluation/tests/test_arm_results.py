import pytest
from tracex_eval import arm_results as ar
from tracex_eval import gates

CASES = [{"id": "a", "labels": [{"weakness_id": "WK-001", "file": "app.js", "line": 10}, {"weakness_id": "WK-015", "file": "e.js", "line": 3}]},
         {"id": "b", "labels": []}]


def arm(**kw):
    base = {"arm": "HM", "config_digest": "cfg", "model": "m", "cases": [
        {"id": "a", "status": "ok", "findings": [{"weakness_id": "WK-001", "path": "app.js", "start": 10, "end": 10}]},
        {"id": "b", "status": "ok", "findings": [{"weakness_id": "WK-016", "path": "x.js", "start": 1, "end": 1}]}]}
    base.update(kw)
    return base


def test_counts_a_hit_a_miss_and_a_false_positive():
    r = ar.score(arm(), CASES)["counts"]
    assert r["WK-001"] == {"tp": 1, "fp": 0, "fn": 0} and r["WK-015"] == {"tp": 0, "fp": 0, "fn": 1} and r["WK-016"]["fp"] == 1


def test_a_failed_case_counts_every_label_as_a_miss():
    doc = arm()
    doc["cases"][0] = {"id": "a", "status": "failed"}
    r = ar.score(doc, CASES)
    assert r["cases_failed"] == 1 and r["counts"]["WK-001"]["fn"] == 1 and r["counts"]["WK-015"]["fn"] == 1


def test_a_result_with_labels_or_missing_cases_is_refused():
    with pytest.raises(ar.ArmResultError):
        ar.score(arm(labels=[]), CASES)
    doc = arm()
    del doc["cases"][1]
    with pytest.raises(ar.ArmResultError, match="exactly the reserve cases"):
        ar.score(doc, CASES)
    doc = arm()
    doc["cases"][0]["findings"][0]["weakness_id"] = "WK-999"
    with pytest.raises(ar.ArmResultError):
        ar.score(doc, CASES)


def test_the_counts_feed_the_gate_evaluator_for_the_reserve():
    base = ar.score(arm(), CASES)["counts"]
    g = {"max_false_positives_per_weakness": 0, "min_pooled_recall_gain_over_baseline": 0.1,
         "min_precision_wilson95_lower_bound": 0.0, "weaknesses_without_holdout_labels": []}
    assert gates.evaluate_half("reserve", base, base, g)["labels"] == 2
