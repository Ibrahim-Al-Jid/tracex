import pytest
from tracex_eval import gates

G = {"max_false_positives_per_weakness": 0, "min_pooled_recall_gain_over_baseline": 0.1,
     "min_precision_wilson95_lower_bound": 0.7, "weaknesses_without_holdout_labels": ["WK-014"]}


def c(tp, fp, fn):
    return {"tp": tp, "fp": fp, "fn": fn}


# The committed holdout: WK-001 1/2, WK-015 3/5, WK-016 2/3 found by the baseline, 0 false positives.
BASE = {"WK-001": c(1, 0, 1), "WK-014": c(0, 0, 0), "WK-015": c(3, 0, 2), "WK-016": c(2, 0, 1)}


def test_baseline_itself_fails_the_precision_gate_on_this_holdout():
    r = gates.evaluate(BASE, BASE, G)
    assert not r["passed"]
    assert r["checks"]["precision_lower_bound"]["wilson95_lower"] == pytest.approx(0.61, abs=0.01)
    assert r["checks"]["recall_gain"]["gain"] == 0


def test_nine_of_ten_with_no_false_positive_passes():
    hyb = {"WK-001": c(2, 0, 0), "WK-014": c(0, 0, 0), "WK-015": c(5, 0, 0), "WK-016": c(2, 0, 1)}
    r = gates.evaluate(BASE, hyb, G)
    assert r["passed"], r


def test_seven_of_ten_clears_recall_gain_but_not_precision():
    hyb = {"WK-001": c(2, 0, 0), "WK-014": c(0, 0, 0), "WK-015": c(3, 0, 2), "WK-016": c(2, 0, 1)}
    r = gates.evaluate(BASE, hyb, G)
    assert r["checks"]["recall_gain"]["passed"] and not r["checks"]["precision_lower_bound"]["passed"]


def test_one_false_positive_in_any_weakness_fails():
    hyb = {"WK-001": c(2, 1, 0), "WK-014": c(0, 0, 0), "WK-015": c(5, 0, 0), "WK-016": c(3, 0, 0)}
    r = gates.evaluate(BASE, hyb, G)
    assert not r["checks"]["false_positives"]["passed"] and not r["passed"]


def test_wk014_is_reported_not_gated():
    hyb = {"WK-001": c(2, 0, 0), "WK-014": c(0, 5, 0), "WK-015": c(5, 0, 0), "WK-016": c(3, 0, 0)}
    r = gates.evaluate(BASE, hyb, G)
    assert r["passed"] and r["reported_only"] == ["WK-014"]


def test_mismatched_label_sets_are_refused():
    hyb = {"WK-001": c(2, 0, 0), "WK-014": c(0, 0, 0), "WK-015": c(5, 0, 0), "WK-016": c(3, 0, 1)}
    with pytest.raises(ValueError):
        gates.evaluate(BASE, hyb, G)
