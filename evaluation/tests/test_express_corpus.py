"""Offline checks of the Express configuration corpus: committed labels, matching and ratios. No network, no Semgrep."""

import json
from pathlib import Path

import pytest
from tracex_eval import express_corpus as ec

REPORT = Path(__file__).resolve().parents[1] / "reports" / "express-config-corpus-semgrep-1.187.0.json"


def _case(labels, ambiguous=()):
    return {"id": "x", "labels": labels, "ambiguous": list(ambiguous)}


def _f(w, path, start, end=None):
    return {"weakness_id": w, "path": path, "start": start, "end": end or start}


def test_committed_labels_are_valid_and_cover_every_weakness():
    cases = ec.load_cases()
    assert len(cases) >= 80
    labelled = {w: 0 for w in ec.WEAKNESSES}
    for c in cases:
        for lab in c["labels"]:
            labelled[lab["weakness_id"]] += 1
    assert all(n >= 2 for n in labelled.values()), labelled


@pytest.mark.parametrize("patch,msg", [
    ({"commit": "abc"}, "40 character"),
    ({"license": "GPL-3.0"}, "licence"),
    ({"repository": "http://example.com/x.git"}, "repository"),
    ({"labels": [{"weakness_id": "WK-999", "file": "a.js", "line": 1}]}, "bad label"),
    ({"labels": [{"weakness_id": "WK-001", "file": "a.js", "line": 0}]}, "bad label"),
])
def test_validate_rejects_bad_entries(patch, msg):
    base = {"id": "a", "repository": "https://github.com/o/r.git", "commit": "0" * 40, "license": "MIT", "labels": []}
    with pytest.raises(ec.CorpusError, match=msg):
        ec.validate({"version": 1, "cases": [{**base, **patch}]})


def test_validate_rejects_duplicate_case_and_label():
    base = {"id": "a", "repository": "https://github.com/o/r.git", "commit": "0" * 40, "license": "MIT", "labels": []}
    with pytest.raises(ec.CorpusError):
        ec.validate({"version": 1, "cases": [base, base]})
    lab = {"weakness_id": "WK-001", "file": "a.js", "line": 3}
    with pytest.raises(ec.CorpusError, match="twice"):
        ec.validate({"version": 1, "cases": [{**base, "labels": [lab, lab]}]})


def test_span_with_window_matches_and_other_weakness_or_file_does_not():
    c = _case([{"weakness_id": "WK-001", "file": "app.js", "line": 70}])
    assert ec.score_case(c, [_f("WK-001", "app.js", 66, 82)])["WK-001"] == {"tp": 1, "fp": 0, "fn": 0}
    far = ec.score_case(c, [_f("WK-001", "app.js", 10, 12)])
    assert far["WK-001"] == {"tp": 0, "fp": 1, "fn": 1} and far["missed"][0]["line"] == 70
    assert ec.score_case(c, [_f("WK-014", "app.js", 70)])["WK-014"]["fp"] == 1
    assert ec.score_case(c, [_f("WK-001", "other.js", 70)])["WK-001"]["fp"] == 1


def test_matching_is_one_to_one():
    c = _case([{"weakness_id": "WK-016", "file": "a.js", "line": 5}])
    s = ec.score_case(c, [_f("WK-016", "a.js", 5), _f("WK-016", "a.js", 5)])
    assert s["WK-016"] == {"tp": 1, "fp": 1, "fn": 0}


def test_ambiguous_line_is_neither_hit_nor_false_positive():
    c = _case([], [{"file": "a.js", "line": 84, "note": "n"}])
    s = ec.score_case(c, [_f("WK-015", "a.js", 84)])
    assert s["WK-015"]["fp"] == 0 and s["ambiguous_findings"] == 1


def test_ratios_without_denominator_are_none_and_wilson_bounds():
    assert ec._rate(0, 0)["value"] is None and ec.wilson(0, 0) is None
    lo, hi = ec.wilson(11, 13)
    assert 0 < lo < 11 / 13 < hi <= 1
    assert ec.wilson(0, 5)[0] == 0.0


def test_archived_report_matches_its_own_counts():
    rep = json.loads(REPORT.read_text())
    assert rep["cases_total"] == len(ec.load_cases()) and rep["cases_scanned"] == rep["cases_total"]
    assert rep["cases_tool_error"] == 0 and rep["cases_sources_missing"] == 0
    for row in rep["by_weakness"].values():
        assert row["tp"] + row["fn"] == row["labelled"]
    assert len(rep["missed"]) == sum(r["fn"] for r in rep["by_weakness"].values())


def test_failed_scan_counts_every_label_as_a_miss():
    case = {"id": "x", "labels": [{"weakness_id": "WK-001", "file": "a.js", "line": 3},
                                  {"weakness_id": "WK-015", "file": "b.js", "line": 9}]}
    s = ec.failed_case_score(case)
    assert s["WK-001"] == {"tp": 0, "fp": 0, "fn": 1} and s["WK-015"] == {"tp": 0, "fp": 0, "fn": 1}
    assert len(s["missed"]) == 2 and s["false_positives"] == []
    summary = ec.summarise([s])
    assert summary["WK-001"]["recall"]["value"] == 0.0 and summary["WK-001"]["precision"]["value"] is None


def test_run_counts_a_case_with_missing_sources_as_misses(monkeypatch, tmp_path):
    case = {"id": "x", "repository": "https://github.com/o/r.git", "commit": "0" * 40, "license": "MIT",
            "labels": [{"weakness_id": "WK-001", "file": "a.js", "line": 3}]}
    monkeypatch.setattr(ec, "load_cases", lambda: [case])
    monkeypatch.setattr(ec, "_dir", lambda c: tmp_path / "absent")
    rep = ec.run("semgrep", tmp_path)
    assert rep["cases_scanned"] == 0 and rep["cases_sources_missing"] == 1
    assert rep["by_weakness"]["WK-001"]["fn"] == 1 and rep["by_weakness"]["WK-001"]["recall"]["value"] == 0.0
    assert rep["missed"] == [{"weakness_id": "WK-001", "file": "a.js", "line": 3, "case": "x"}]
