"""Offline checks of the npm checks corpus harness: label validation and scoring. No network, no corpus sources."""

import pytest
from tracex_eval import npm_checks_corpus as nc

UNPINNED = "ic.npm.unpinned-dependency-range"
LOCK = "ic.npm.insecure-lockfile-source"


def _labels(findings=(), files=()):
    return {"version": 1, "findings": list(findings), "lockfile_files": list(files)}


def _lab(line, correct=True, locator="exact", check=UNPINNED):
    return {"case": "a", "check_id": check, "path": "package.json", "line": line, "correct": correct, "locator": locator}


def _res(line, check=UNPINNED, path="package.json"):
    return {"check_id": check, "path": path, "start": line, "end": line}


def test_committed_labels_are_valid_and_cover_the_checks_that_found_something():
    doc = nc.load_labels()
    checks = {e["check_id"] for e in doc["findings"]} | {e["check_id"] for e in doc["lockfile_files"]}
    assert checks == set(nc.CHECK_IDS) - {"ic.npm.insecure-npmrc"}
    assert "ic.npm.insecure-npmrc" in doc["no_positive"]


@pytest.mark.parametrize("patch", [
    {"check_id": "ic.npm.made-up"}, {"check_id": LOCK}, {"line": 0}, {"correct": "yes"}, {"locator": "close"},
])
def test_validate_rejects_bad_findings(patch):
    with pytest.raises(nc.LabelError):
        nc.validate(_labels([{**_lab(3), **patch}]))


def test_validate_rejects_repeats_and_a_wrong_lockfile_entry():
    with pytest.raises(nc.LabelError, match="twice"):
        nc.validate(_labels([_lab(3), _lab(3)]))
    with pytest.raises(nc.LabelError, match="bad lockfile"):
        nc.validate(_labels(files=[{"case": "a", "check_id": UNPINNED, "path": "x", "findings": 1, "correct": True}]))


def test_precision_counts_correct_over_all_and_keeps_the_locator_apart():
    labels = _labels([_lab(3), _lab(4, locator="wrong"), _lab(5, correct=False)])
    rep = nc.score({"a": [_res(3), _res(4), _res(5)]}, labels)
    row = rep["by_check"][UNPINNED]
    assert (row["findings"], row["correct"]) == (3, 2)
    assert row["precision"]["value"] == round(2 / 3, 3) and row["exact_locator"]["k"] == 2
    assert [p["line"] for p in rep["problems"]["incorrect"]] == [5]
    assert [p["line"] for p in rep["problems"]["wrong_locator"]] == [4]


def test_a_finding_nobody_judged_and_a_label_with_no_finding_are_both_reported():
    rep = nc.score({"a": [_res(3), _res(9)]}, _labels([_lab(3), _lab(7)]))
    assert [p["line"] for p in rep["problems"]["unlabelled"]] == [9]
    assert rep["problems"]["stale_label"] == [["a", UNPINNED, "package.json", 7]]


def test_a_check_with_no_finding_has_no_rate_and_says_why():
    rep = nc.score({"a": []}, {**_labels(), "no_positive": {"ic.npm.insecure-npmrc": "none in the corpus"}})
    row = rep["by_check"]["ic.npm.insecure-npmrc"]
    assert row["precision"]["value"] is None and row["note"] == "none in the corpus"


def test_lockfile_findings_are_judged_per_file_and_a_changed_count_is_reported():
    lock = {"case": "a", "check_id": LOCK, "path": "package-lock.json", "findings": 3, "correct": True}
    rep = nc.score({"a": [_res(n, LOCK, "package-lock.json") for n in (1, 2, 3, 4)]}, _labels(files=[lock]))
    row = rep["by_check"][LOCK]
    assert row["findings"] == 4 and row["lockfiles"]["n"] == 1 and row["lockfiles"]["value"] == 1.0
    assert rep["problems"]["count_differs"] == [{"case": "a", "path": "package-lock.json", "labelled": 3, "found": 4}]


def test_the_shipped_checks_run_over_a_tree_and_report_a_planted_unpinned_range(tmp_path):
    (tmp_path / "package.json").write_text('{\n "dependencies": {\n  "left-pad": "*"\n }\n}\n')
    out = nc.run_checks(tmp_path)
    assert [(r["check_id"], r["start"]) for r in out["results"]] == [(UNPINNED, 3)]


def test_the_committed_report_agrees_with_the_committed_labels():
    import json
    from pathlib import Path

    rep = json.loads((Path(__file__).resolve().parents[1] / "reports" / "npm-checks-express-corpus.json").read_text())
    labels = nc.load_labels()
    assert rep["cases_scanned"] == rep["cases_total"] == 88 and not rep["cases_sources_missing"]
    assert rep["files_unparsed"] == 0
    assert rep["problems"]["unlabelled"] == [] and rep["problems"]["stale_label"] == [] and rep["problems"]["count_differs"] == []
    per_line = sum(1 for e in labels["findings"] if e["check_id"] == UNPINNED)
    assert rep["by_check"][UNPINNED]["findings"] == per_line
    assert rep["by_check"][LOCK]["findings"] == sum(e["findings"] for e in labels["lockfile_files"])
    assert len(rep["problems"]["wrong_locator"]) == sum(e["locator"] == "wrong" for e in labels["findings"])
