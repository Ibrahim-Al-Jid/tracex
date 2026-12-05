"""OpenSSF CVE Benchmark harness: metadata integrity and the scoring logic (the Semgrep call is replaced by a fake)."""
from __future__ import annotations

import contextlib
import io
import json
import re
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from tracex_eval import ossf

RULES = Path(__file__).resolve().parents[2] / "rules"


def test_vendored_metadata_is_complete_and_well_formed():
    cases = ossf.load_cases()
    assert len(cases) == 223
    for c in cases:
        assert isinstance(c["CWEs"], list) and all(re.fullmatch(r"[0-9a-f]{7,40}", c[k]["commit"]) for k in ("prePatch", "postPatch"))
    # upstream data quirks, recorded in PROVENANCE.md: two fixed-commit ids are not full 40-character hashes
    assert sorted(c["CVE"] for c in cases if len(c["postPatch"]["commit"]) != 40) == ["CVE-2017-18352", "CVE-2018-11093"]


def test_rule_scope_comes_from_the_rules_not_a_constant(tmp_path):
    # The pack's four Express checks, one weakness each: session cookie without `secure` (WK-001), without `httpOnly`
    # (WK-014), unconditional errorhandler (WK-015), CORS reflecting any origin with credentials (WK-016).
    assert ossf.rule_cwes(RULES) == {"CWE-614", "CWE-1004", "CWE-215", "CWE-942"}
    # And the scope is read from the rule files rather than hardcoded: a rule with a CWE the pack does not have yet
    # widens it without touching this harness.
    (tmp_path / "wk-999.yml").write_text("    metadata:\n      cwe: 'CWE-079'\n")
    assert ossf.rule_cwes(tmp_path) == {"CWE-079"}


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


def test_two_labelled_instances_are_scored_separately(tmp_path, monkeypatch):
    """A case that labels two instances is not fully detected by finding one of them."""
    case = {"CVE": "CVE-Z", "CWEs": ["CWE-614"], "prePatch": {"weaknesses": [
        {"location": {"file": "a.js", "line": 10}},
        {"location": {"file": "b.js", "line": 20}}]}}
    monkeypatch.setattr(ossf, "SOURCES", tmp_path)
    for side in ("pre", "post"):
        (tmp_path / "CVE-Z" / side).mkdir(parents=True)
    answers = {"pre": [{"path": "a.js", "line": 10, "rule": "r"}], "post": []}
    monkeypatch.setattr(ossf, "scan", lambda s, r, target: (answers[target.name], None))
    r = ossf._case("semgrep", RULES, {"CWE-614"}, case)
    assert r["line_hit"] is True  # the case was detected at all
    assert (r["weaknesses_total"], r["weaknesses_file_hit"], r["weaknesses_line_hit"]) == (2, 1, 1)
    # Finding both instances is the only way to score both.
    answers["pre"] = [{"path": "a.js", "line": 10, "rule": "r"}, {"path": "b.js", "line": 18, "rule": "r"}]
    r = ossf._case("semgrep", RULES, {"CWE-614"}, case)
    assert (r["weaknesses_total"], r["weaknesses_line_hit"]) == (2, 2)


def test_the_report_counts_instances_not_only_cases(monkeypatch):
    monkeypatch.setattr(ossf, "load_cases", lambda subset=False: [{"CVE": "CVE-A", "CWEs": []}])
    monkeypatch.setattr(ossf, "_case", lambda *a: {
        "cve": "CVE-A", "status": "ok", "cwe_in_rule_scope": False, "pre_findings": 1, "post_findings": 0,
        "file_hit": True, "line_hit": True, "weaknesses_total": 3, "weaknesses_file_hit": 1, "weaknesses_line_hit": 1})
    report = ossf.run("semgrep", RULES)
    assert report["line_hits"] == 1 and report["file_hits"] == 1  # one case detected
    assert (report["weaknesses_total"], report["weaknesses_file_hit"], report["weaknesses_line_hit"]) == (3, 1, 1)


def _write_case(root, name, doc):
    cases = root / "CVEs"
    cases.mkdir(parents=True, exist_ok=True)
    (cases / name).write_text(doc if isinstance(doc, str) else json.dumps(doc))


GOOD_CASE = {"CVE": "CVE-A", "repository": "https://github.com/o/r.git", "CWEs": ["CWE-614"],
             "prePatch": {"commit": "a" * 40, "weaknesses": [{"location": {"file": "a.js", "line": 1}}]},
             "postPatch": {"commit": "b" * 40}}


@pytest.mark.parametrize(("field", "bad"), [
    ("CWEs", ["614"]),
    ("CWEs", "CWE-614"),
    ("prePatch", {"commit": "not-a-commit"}),
    ("postPatch", {}),
    ("repository", "git@github.com:o/r.git"),
])
def test_a_malformed_case_names_its_file_and_the_field(tmp_path, monkeypatch, field, bad):
    """A vendored case that is not what the harness reads fails by name, not with a KeyError inside the scan pool."""
    case = {**GOOD_CASE, field: bad}
    _write_case(tmp_path, "CVE-A.json", case)
    monkeypatch.setattr(ossf, "ROOT", tmp_path)
    with pytest.raises(ValueError, match="CVE-A.json"):
        ossf.load_cases()


def test_a_weakness_without_a_usable_location_is_rejected(tmp_path, monkeypatch):
    case = {**GOOD_CASE, "prePatch": {"commit": "a" * 40, "weaknesses": [{"location": {"file": "a.js", "line": 0}}]}}
    _write_case(tmp_path, "CVE-B.json", case)
    monkeypatch.setattr(ossf, "ROOT", tmp_path)
    with pytest.raises(ValueError, match="location"):
        ossf.load_cases()
    # And a case with no labelled weakness at all is fine: some cases only record the fix.
    _write_case(tmp_path, "CVE-B.json", {**GOOD_CASE, "prePatch": {"commit": "a" * 40}})
    assert len(ossf.load_cases()) == 1


def test_weaknesses_that_is_not_a_list_is_rejected_by_name(tmp_path, monkeypatch):
    """A null or scalar `weaknesses` would pass a loose check and then raise TypeError inside the scan pool."""
    monkeypatch.setattr(ossf, "ROOT", tmp_path)
    for bad in (None, "a.js", 3):
        _write_case(tmp_path, "CVE-N.json", {**GOOD_CASE, "prePatch": {"commit": "a" * 40, "weaknesses": bad}})
        with pytest.raises(ValueError, match="weaknesses must be a list"):
            ossf.load_cases()


def test_unreadable_tool_output_is_a_tool_error_for_that_case(tmp_path, monkeypatch):
    (tmp_path / "target").mkdir()
    monkeypatch.setattr(ossf.subprocess, "run",
                        lambda *a, **k: SimpleNamespace(returncode=0, stdout="not json at all", stderr=""))
    findings, error = ossf.scan("semgrep", RULES, tmp_path / "target")
    assert findings == [] and error is not None and "unreadable" in error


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


def test_subset_is_small_valid_and_matches_the_vendored_metadata():
    ids = ossf.load_subset()
    known = {c["CVE"]: c for c in ossf.load_cases()}
    assert 10 <= len(ids) <= 20  # small enough to download and scan in minutes, big enough to mean something
    assert len(set(ids)) == len(ids)
    assert set(ids) <= set(known)
    doc = json.loads(ossf.SUBSET.read_text())
    assert doc["dataset"].endswith("@91c59fd54b2b768c0f310bb0027d2ac59cdf74d4")
    for entry in doc["cases"]:
        assert entry["cwes"] == known[entry["cve"]]["CWEs"]  # the copy never drifts from the vendored labels
    assert {c["CVE"] for c in ossf.load_cases(subset=True)} == set(ids)


def test_subset_scope_only_fetches_and_scans_its_own_cases(tmp_path, monkeypatch):
    ids = ossf.load_subset()
    downloaded: list[str] = []

    def fake_download(slug, commit, dest):
        downloaded.append(slug)
        dest.mkdir(parents=True)
        (dest / "f").write_text(slug)

    monkeypatch.setattr(ossf, "SOURCES", tmp_path / "sources")
    monkeypatch.setattr(ossf, "DIGESTS", tmp_path / "sources.digests.json")
    monkeypatch.setattr(ossf, "_download", fake_download)
    assert ossf.fetch(subset=True) == 0
    assert len(downloaded) == 2 * len(ids)  # vulnerable and fixed side, nothing else
    monkeypatch.setattr(ossf, "scan", lambda s, r, t: ([], None))
    report = ossf.run("semgrep", RULES, subset=True)
    assert report["scope"] == "subset"
    assert report["cases_total"] == len(ids)
    assert [r["cve"] for r in report["results"]] == sorted(ids)


def test_subset_naming_an_unknown_case_fails_loudly(tmp_path, monkeypatch):
    bad = tmp_path / "subset.json"
    bad.write_text(json.dumps({"dataset": "x", "cases": [{"cve": "CVE-NOT-IN-BENCHMARK"}]}))
    monkeypatch.setattr(ossf, "SUBSET", bad)
    with pytest.raises(ValueError, match="does not have"):
        ossf.load_cases(subset=True)


class _Response:
    def __init__(self, data: bytes) -> None:
        self.data = data

    def read(self, n: int = -1) -> bytes:
        return self.data[:n] if n >= 0 else self.data


def _tar_gz(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, body in files.items():
            info = tarfile.TarInfo(f"acme-web-{'a' * 7}/{name}")
            info.size = len(body)
            tf.addfile(info, io.BytesIO(body))
    return buf.getvalue()


def _serving(data: bytes):
    return lambda url, timeout: contextlib.nullcontext(_Response(data))


def test_a_small_archive_is_extracted_and_renamed_into_place(tmp_path, monkeypatch):
    monkeypatch.setattr(ossf.urllib.request, "urlopen", _serving(_tar_gz({"src/a.js": b"a", "README.md": b"r"})))
    ossf._download("acme/web", "a" * 40, tmp_path / "src")
    assert (tmp_path / "src" / "src" / "a.js").read_bytes() == b"a"
    assert (tmp_path / "src" / "README.md").read_bytes() == b"r"
    assert not (tmp_path / "src.part").exists()


def test_an_archive_that_expands_past_the_total_cap_keeps_nothing(tmp_path, monkeypatch):
    """The compressed cap bounded the download, and every member was then read whole with no bound on what the
    archive expands to: a few megabytes of compressible bytes could fill the disk. This is what a refusal costs."""
    data = _tar_gz({"a.js": b"x" * 4000, "b.js": b"y" * 4000})
    monkeypatch.setattr(ossf.urllib.request, "urlopen", _serving(data))
    monkeypatch.setattr(ossf, "MAX_EXTRACTED_BYTES", 5000)
    with pytest.raises(ValueError, match="expands past"):
        ossf._download("acme/web", "a" * 40, tmp_path / "src")
    assert not (tmp_path / "src").exists() and not (tmp_path / "src.part").exists()


def test_one_member_over_the_member_cap_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(ossf.urllib.request, "urlopen", _serving(_tar_gz({"big.js": b"x" * 4000})))
    monkeypatch.setattr(ossf, "MAX_MEMBER_BYTES", 1000)
    with pytest.raises(ValueError, match="larger than"):
        ossf._download("acme/web", "a" * 40, tmp_path / "src")
    assert not (tmp_path / "src").exists() and not (tmp_path / "src.part").exists()
