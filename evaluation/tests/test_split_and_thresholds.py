"""The frozen split, its baseline, and the unapproved thresholds. Offline: no network, no Semgrep."""

import json
from pathlib import Path

import pytest
from tracex_eval import express_corpus as ec
from tracex_eval import split, thresholds

BASELINE = Path(__file__).resolve().parents[1] / "reports" / "express-config-baseline-by-split.json"
REPORT = Path(__file__).resolve().parents[1] / "reports" / "express-config-corpus-semgrep-1.187.0.json"


def test_committed_split_is_exactly_what_the_rule_produces():
    assert split.load() == split.freeze(), "the split moved: freezing again must give the committed file"


def test_split_is_a_partition_of_the_corpus_and_keeps_every_multi_case_weakness_on_both_sides():
    s = split.load()
    ids = {c["id"] for c in ec.load_cases()}
    assert set(s["development"]) | set(s["holdout"]) == ids and not set(s["development"]) & set(s["holdout"])
    assert s["cases_sha256"] == split.cases_digest(), "a label changed: the split must be re-frozen under a new version"
    held = {x["weakness_id"] for c in ec.load_cases() if c["id"] in set(s["holdout"]) for x in c["labels"]}
    assert {"WK-001", "WK-015", "WK-016"} <= held


def test_split_does_not_depend_on_any_scan_result(monkeypatch):
    cases = ec.load_cases()
    before = split.assign(cases)
    for c in cases:  # only labels and ids are read; a changed finding list on the case changes nothing
        c["findings"] = ["x"]
    assert split.assign(cases) == before


def test_changing_one_label_is_caught_by_the_digest(monkeypatch, tmp_path):
    changed = tmp_path / "cases.json"
    changed.write_bytes(ec.CASES.read_bytes() + b" ")
    monkeypatch.setattr(ec, "CASES", changed)
    assert split.cases_digest() != split.load()["cases_sha256"]


def test_baseline_by_split_adds_up_to_the_archived_whole_run():
    base = json.loads(BASELINE.read_text(encoding="utf-8"))
    whole = json.loads(REPORT.read_text(encoding="utf-8"))["by_weakness"]
    for w in ec.WEAKNESSES:
        for k in ("tp", "fp", "fn"):
            assert sum(base[p]["by_weakness"][w][k] for p in ("development", "holdout")) == whole[w][k]
    again = split.summarise_by_split(json.loads(REPORT.read_text(encoding="utf-8")), split.load())
    assert {k: base[k] for k in again} == json.loads(json.dumps(again)), "regenerate with `python -m tracex_eval.split baseline`"


def test_thresholds_are_approved_unchanged_and_scoring_accepts_them():
    doc = thresholds.require_approved()
    assert doc["approved_by"] == "Ibrahim Hamdy" and doc["approved_on"] == "2026-12-04"
    assert doc["gates"] == {"max_false_positives_per_weakness": 0, "min_pooled_recall_gain_over_baseline": 0.1,
                            "min_precision_wilson95_lower_bound": 0.7, "weaknesses_without_holdout_labels": ["WK-014"]}


def test_a_proposed_or_unsigned_threshold_file_is_refused(monkeypatch):
    base = thresholds.load()
    for change in ({"status": "proposed"}, {"approved_by": None}, {"approved_on": None}):
        monkeypatch.setattr(thresholds, "load", lambda change=change: {**base, **change})
        with pytest.raises(thresholds.ThresholdsNotApproved):
            thresholds.require_approved()


def test_a_failed_case_counts_as_misses_in_its_half():
    s = split.load()
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    by_id = {r["id"]: r for r in report["results"]}
    case = next(c for c in ec.load_cases() if c["id"] in set(s["holdout"]) and c.get("labels")
                and by_id[c["id"]]["score"][c["labels"][0]["weakness_id"]]["tp"] == 1)
    w = case["labels"][0]["weakness_id"]
    base = split.summarise_by_split(json.loads(REPORT.read_text(encoding="utf-8")), s)["holdout"]
    by_id[case["id"]].clear()
    by_id[case["id"]].update({"id": case["id"], "status": "tool_error", "detail": "forced"})
    after = split.summarise_by_split(report, s)["holdout"]
    assert after["cases_scanned"] == base["cases_scanned"] - 1
    assert after["by_weakness"][w]["tp"] == base["by_weakness"][w]["tp"] - 1
    assert after["by_weakness"][w]["fn"] == base["by_weakness"][w]["fn"] + 1
    assert after["by_weakness"][w]["labelled"] == base["by_weakness"][w]["labelled"]


AFTER_FIXES_REPORT = Path(__file__).resolve().parents[1] / "reports" / "express-config-corpus-semgrep-1.187.0-after-r1-2-rule-fixes.json"
AFTER_FIXES_BASELINE = Path(__file__).resolve().parents[1] / "reports" / "express-config-baseline-by-split-after-r1-2-fixes.json"


def test_after_fix_baseline_is_the_archived_report_re_aggregated_per_half():
    doc = json.loads(AFTER_FIXES_BASELINE.read_text(encoding="utf-8"))
    report = json.loads(AFTER_FIXES_REPORT.read_text(encoding="utf-8"))
    again = split.summarise_by_split(report, split.load())
    assert doc["source_report"] == AFTER_FIXES_REPORT.name and doc["split_version"] == split.VERSION
    assert {p: doc[p] for p in ("development", "holdout")} == json.loads(json.dumps(again))  # tuples become lists on disk
    assert report["cases_scanned"] == report["cases_total"] == 88, "the baseline must rest on a complete run"
