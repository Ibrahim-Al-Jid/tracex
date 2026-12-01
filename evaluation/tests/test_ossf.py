"""OpenSSF CVE Benchmark harness: metadata integrity and the scoring logic (the Semgrep call is replaced by a fake)."""
from __future__ import annotations

import re
from pathlib import Path

from tracex_eval import ossf

RULES = Path(__file__).resolve().parents[2] / "rules"


def test_vendored_metadata_is_complete_and_well_formed():
    cases = ossf.load_cases()
    assert len(cases) == 223
    for c in cases:
        assert isinstance(c["CWEs"], list) and all(re.fullmatch(r"[0-9a-f]{7,40}", c[k]["commit"]) for k in ("prePatch", "postPatch"))
    # upstream data quirks, recorded in PROVENANCE.md: two fixed-commit ids are not full 40-character hashes
    assert sorted(c["CVE"] for c in cases if len(c["postPatch"]["commit"]) != 40) == ["CVE-2017-18352", "CVE-2018-11093"]


def test_rule_scope_comes_from_the_rules_not_a_constant():
    assert ossf.rule_cwes(RULES) == {"CWE-614"}


def test_scoring_requires_file_and_line_and_checks_the_fixed_commit(tmp_path, monkeypatch):
    case = {"CVE": "CVE-X", "CWEs": ["CWE-614"], "prePatch": {"weaknesses": [{"location": {"file": "a.js", "line": 10}}]}}
    monkeypatch.setattr(ossf, "SOURCES", tmp_path)
    for side in ("pre", "post"):
        (tmp_path / "CVE-X" / side).mkdir(parents=True)
    answers = {"pre": [{"path": "a.js", "line": 12, "rule": "r"}], "post": [{"path": "other.js", "line": 1, "rule": "r"}]}
    monkeypatch.setattr(ossf, "scan", lambda s, r, target: (answers[target.name], None))
    r = ossf._case("semgrep", RULES, {"CWE-614"}, case)
    assert r["line_hit"] and r["file_hit"] and r["cwe_in_rule_scope"] and r["post_findings"] == 1
    answers["pre"] = [{"path": "a.js", "line": 40, "rule": "r"}]
    r = ossf._case("semgrep", RULES, {"CWE-614"}, case)
    assert r["file_hit"] and not r["line_hit"]  # right file, wrong line is not a line hit
    answers["pre"] = [{"path": "b.js", "line": 10, "rule": "r"}]
    assert not ossf._case("semgrep", RULES, {"CWE-614"}, case)["file_hit"]


def test_missing_sources_and_tool_errors_are_reported_not_counted(tmp_path, monkeypatch):
    case = {"CVE": "CVE-Y", "CWEs": ["CWE-79"], "prePatch": {"weaknesses": []}}
    monkeypatch.setattr(ossf, "SOURCES", tmp_path)
    assert ossf._case("s", RULES, set(), case)["status"] == "sources_missing"
    for side in ("pre", "post"):
        (tmp_path / "CVE-Y" / side).mkdir(parents=True)
    monkeypatch.setattr(ossf, "scan", lambda s, r, t: ([], "exit 2: boom"))
    assert ossf._case("s", RULES, set(), case)["status"] == "tool_error"


def test_tree_digest_changes_with_content(tmp_path):
    (tmp_path / "f").write_text("a")
    d1 = ossf.tree_digest(tmp_path)
    (tmp_path / "f").write_text("b")
    assert d1 != ossf.tree_digest(tmp_path)
