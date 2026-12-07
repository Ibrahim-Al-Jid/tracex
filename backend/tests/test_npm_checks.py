"""R1.2 C6 follow-up: npm checks beyond the Express rules (WK-017, WK-018, WK-019), internal-checks tool version 2.

The check functions are tested directly (they are standard-library Python that runs in the sandbox). The end-to-end cases run
the real pipeline through the sandbox on the same fixtures the capabilities declare.
"""
from __future__ import annotations

import importlib.util
import json

import pytest
from tests.test_dependency_scan import _coverage, _report, _run, needs_tools

from tracex.core.limits import repo_root
from tracex.intelligence.tools.registry import load_registry

REPO = repo_root()
spec = importlib.util.spec_from_file_location("internal_checks", REPO / "analyzer-runtime/checks/internal_checks.py")
ic = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
spec.loader.exec_module(ic)  # type: ignore[union-attr]


def pkg(deps: dict[str, str]) -> str:
    return json.dumps({"name": "x", "dependencies": deps}, indent=2)


@pytest.mark.parametrize("spec_", [
    "git+https://github.com/a/b.git#main", "git://github.com/a/b.git", "github:a/b", "a/b", "a/b#v1", "gitlab:a/b",
    "https://example.com/x.tgz", "http://example.com/x.tgz", "file:../x", "link:../x", "../x", "./x", "/abs/x",
])
def test_non_registry_specs_are_flagged(spec_):
    found, parsed = ic.check_package("package.json", pkg({"left-pad": spec_}))
    assert parsed and [f["check_id"] for f in found] == ["ic.npm.non-registry-dependency"]
    assert found[0]["start"] == found[0]["end"] == 4  # the line of the dependency


@pytest.mark.parametrize("spec_", ["1.2.3", "^1.2.3", "~1.2", ">=1 <2", "1.x", "npm:express@4.21.2", "workspace:*", "workspace:^",
                                   "1.2.3 - 2.0.0", "latest-ish"])
def test_registry_specs_are_not_flagged_as_non_registry(spec_):
    found, _ = ic.check_package("package.json", pkg({"left-pad": spec_}))
    assert "ic.npm.non-registry-dependency" not in [f["check_id"] for f in found]


def test_unpinned_and_non_registry_are_distinct_findings():
    found, _ = ic.check_package("package.json", pkg({"a": "*", "b": "github:x/y"}))
    assert sorted(f["check_id"] for f in found) == ["ic.npm.non-registry-dependency", "ic.npm.unpinned-dependency-range"]


@pytest.mark.parametrize("line,hit", [
    ('      "resolved": "http://registry.example.com/a/-/a-1.0.0.tgz"', True),
    ('      "resolved": "git://github.com/a/b.git#abc"', True),
    ('  resolved "http://registry.yarnpkg.com/a/-/a-1.0.0.tgz#abc"', True),
    ("    resolution: {tarball: http://example.com/a.tgz}", True),
    ('      "resolved": "https://registry.npmjs.org/a/-/a-1.0.0.tgz"', False),
    ('      "resolved": "git+ssh://git@github.com/a/b.git#abc"', False),
    ('      "name": "http://not-a-source"', False),
])
def test_insecure_lockfile_source_pattern(line, hit):
    assert bool(ic.INSECURE_SOURCE.search(line)) is hit


@pytest.mark.parametrize("line,hit", [
    ("strict-ssl=false", True), ("strict-ssl = false", True), ("registry=http://registry.example.com/", True),
    ("@scope:registry=http://r.example.com/", True), ("registry=https://registry.npmjs.org/", False),
    ("strict-ssl=true", False), ("; strict-ssl=false", False), ("# registry=http://old", False),
    # A quoted value is read by npm the same way; two real files wrote it (see NPMRC-REAL-FILES.md).
    ('registry = "http://registry.example.com"', True), ("registry='http://registry.example.com'", True),
    ('@scope:registry = "http://r.example.com"', True), ('registry = "https://registry.example.com"', False),
])
def test_insecure_npmrc_pattern(line, hit):
    assert bool(ic.INSECURE_NPMRC.search(line)) is hit


def test_a_dependency_written_comma_first_is_reported_on_its_own_line():
    # Found on the Express corpus (sergiogama__chatbot): a leading comma hid the key from the line finder, which fell back
    # to line 1 and gave the finding an identity that moves with the first line of the file.
    text = '{\n  "name": "x",\n  "dependencies": {\n    "a": "1.0.0"\n  , "dotenv": "*"\n  }\n}\n'
    found, parsed = ic.check_package("package.json", text)
    assert parsed and [(f["check_id"], f["start"]) for f in found] == [("ic.npm.unpinned-dependency-range", 5)]


def test_results_carry_a_line_number_and_never_the_line(tmp_path):
    (tmp_path / ".npmrc").write_text("//registry.example.com/:_authToken=SECRET-TOKEN-VALUE\nstrict-ssl=false\n")
    (tmp_path / "package-lock.json").write_text('{"packages": {"a": {\n"resolved": "http://h.example/a.tgz"}}}\n')
    out = tmp_path / "out.json"
    assert ic.main(tmp_path, out) == 0
    raw = out.read_text()
    assert "SECRET-TOKEN-VALUE" not in raw and "h.example" not in raw  # locators only
    doc = json.loads(raw)
    got = sorted((r["check_id"], r["start"]) for r in doc["results"])
    assert got == [("ic.npm.insecure-lockfile-source", 2), ("ic.npm.insecure-npmrc", 2)]
    assert sorted(doc["scanned"]) == [".npmrc", "package-lock.json"]


def test_vendored_and_symlinked_files_are_skipped(tmp_path):
    (tmp_path / "node_modules/x").mkdir(parents=True)
    (tmp_path / "node_modules/x/.npmrc").write_text("strict-ssl=false\n")
    (tmp_path / "real.npmrc").write_text("strict-ssl=false\n")
    (tmp_path / ".npmrc").symlink_to(tmp_path / "real.npmrc")
    out = tmp_path / "out.json"
    ic.main(tmp_path, out)
    assert json.loads(out.read_text())["results"] == []


def test_registry_declares_the_new_checks_consistently():
    reg = load_registry()
    # the state is named per capability, so a promotion moves one line here and the other two keep saying what they said
    for wk, cap, rule, state in [
            ("WK-017", "CAP-WK-017-npm-non-registry-dependency", "ic.npm.non-registry-dependency", "supported"),
            ("WK-018", "CAP-WK-018-npm-insecure-lockfile-source", "ic.npm.insecure-lockfile-source", "implemented"),
            ("WK-019", "CAP-WK-019-npm-insecure-npmrc", "ic.npm.insecure-npmrc", "implemented")]:
        # WK-018 is shared with the Python lockfile check, so the refs are checked as members rather than as the whole list
        assert cap in reg.weaknesses[wk]["capability_refs"] and rule in reg.weaknesses[wk]["rule_refs"]
        c = reg.capabilities[cap]
        assert c["tool_id"] == "internal-checks" and c["support_state"] == state and c["tool_version"] == "3"
        assert reg.tools["internal-checks"]["builtin_rules"][rule] == wk
    assert reg.tools["internal-checks"]["version"] == "3"
    assert not reg.errors


@needs_tools
@pytest.mark.parametrize("fixture,wk,line,path,expected_state", [("wk-017", "WK-017", 6, "package.json", "validated"),
                                                         ("wk-018", "WK-018", 7, "package-lock.json", "needs_review"),
                                                         ("wk-019", "WK-019", 2, ".npmrc", "needs_review")])
def test_positive_fixture_gives_one_finding_and_clean_gives_none(fresh_db_url, tmp_path, fixture, wk, line, path,
                                                                 expected_state):
    check = {"wk-017": "CAP-WK-017-npm-non-registry-dependency", "wk-018": "CAP-WK-018-npm-insecure-lockfile-source",
             "wk-019": "CAP-WK-019-npm-insecure-npmrc"}[fixture]
    eng, state = _run(fresh_db_url, tmp_path / "pos", REPO / "engine/checks" / check / "fixtures/positive")
    assert state == "completed"
    findings = [f for f in _report(eng)["findings"] if f["weakness_id"] == wk]
    assert len(findings) >= 1 and findings[0]["locator"]["path"] == path and findings[0]["locator"]["start_line"] == line
    assert findings[0]["validation_state"] == expected_state  # WK-017's capability is supported and reaches E3; the others wait
    # the clean fixture of each capability runs in test_fixture_suite.py, which owns the two-database parity setup


@needs_tools
def test_capability_without_its_file_is_not_applicable_with_a_reason(fresh_db_url, tmp_path):
    eng, state = _run(fresh_db_url, tmp_path, REPO / "engine/checks/CAP-WK-003-npm-lifecycle-script/fixtures/clean")
    cov = _coverage(eng)
    state_, reason = cov["CAP-WK-019-npm-insecure-npmrc"]
    assert state_ == "not_applicable" and "no .npmrc" in reason
    assert cov["CAP-WK-017-npm-non-registry-dependency"][0] == "executed"
