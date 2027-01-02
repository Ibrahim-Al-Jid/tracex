"""The dependency audit gate's decision, driven from recorded auditor output.

The two auditors need the network and a resolved environment, so the job in CI runs them and this reads what they wrote.
What is tested here is the rule: an advisory nobody recorded fails, a recorded advisory whose fix exists fails, a record
that no longer matches what the auditors report fails, and a record without a reason fails.
"""

from __future__ import annotations

import importlib.util
import json

import pytest
import yaml

from tracex.core.limits import repo_root

REPO = repo_root()
_SPEC = importlib.util.spec_from_file_location("dependency_audit", REPO / "scripts" / "dependency_audit.py")
audit = importlib.util.module_from_spec(_SPEC)  # type: ignore[arg-type]
_SPEC.loader.exec_module(audit)  # type: ignore[union-attr]


def pip_report(*vulns: tuple[str, str, bool]) -> dict:
    by_package: dict[str, dict] = {}
    for advisory, name, fixable in vulns:
        dependency = by_package.setdefault(name, {"name": name, "version": "1.0", "vulns": []})
        dependency["vulns"].append({"id": advisory, "fix_versions": ["1.1"] if fixable else []})
    return {"dependencies": list(by_package.values())}


def npm_report(*advisories: tuple[str, str, bool]) -> dict:
    vulnerabilities = {}
    for ghsa, package, fixable in advisories:
        vulnerabilities[package] = {
            "severity": "high", "fixAvailable": {"name": package, "version": "2.0"} if fixable else False,
            "via": [{"source": 1, "url": f"https://github.com/advisories/{ghsa}", "title": "x"}],
        }
    return {"vulnerabilities": vulnerabilities}


def record(*entries: dict) -> dict[str, dict]:
    return {f"{entry['ecosystem']}:{entry['id']}": entry for entry in entries}


def test_a_clean_pair_and_an_empty_record_pass() -> None:
    assert audit.problems({"dependencies": []}, {"vulnerabilities": {}}, {}) == []


def test_an_advisory_nobody_recorded_fails_and_says_whether_a_fix_exists() -> None:
    found = audit.problems(pip_report(("PYSEC-2026-1", "demo", False)), {"vulnerabilities": {}}, {})
    assert len(found) == 1 and "PYSEC-2026-1" in found[0] and "record it with a reason" in found[0]

    fixable = audit.problems(pip_report(("PYSEC-2026-2", "demo", True)), {"vulnerabilities": {}}, {})
    assert len(fixable) == 1 and "a fix is available" in fixable[0]


def test_a_recorded_advisory_with_no_fix_passes() -> None:
    record_ = record({"ecosystem": "pypi", "id": "PYSEC-2026-1", "package": "demo",
                      "reason": "the only affected call is not used, and the maintainer's fix needs a major upgrade"})
    assert audit.problems(pip_report(("PYSEC-2026-1", "demo", False)), {"vulnerabilities": {}}, record_) == []


def test_a_recorded_advisory_whose_fix_exists_fails() -> None:
    record_ = record({"ecosystem": "pypi", "id": "PYSEC-2026-2", "package": "demo", "reason": "we will get to it"})
    found = audit.problems(pip_report(("PYSEC-2026-2", "demo", True)), {"vulnerabilities": {}}, record_)
    assert len(found) == 1 and "upgrade instead" in found[0]


def test_a_record_without_a_reason_fails() -> None:
    record_ = record({"ecosystem": "pypi", "id": "PYSEC-2026-1", "package": "demo", "reason": "  "})
    found = audit.problems(pip_report(("PYSEC-2026-1", "demo", False)), {"vulnerabilities": {}}, record_)
    assert len(found) == 1 and "without a reason" in found[0]


def test_a_record_the_auditors_no_longer_report_fails() -> None:
    record_ = record({"ecosystem": "npm", "id": "GHSA-aaaa-bbbb-cccc", "package": "left-pad", "reason": "no fix"})
    found = audit.problems({"dependencies": []}, {"vulnerabilities": {}}, record_)
    assert len(found) == 1 and "stale" in found[0]


def test_an_npm_advisory_is_read_from_its_ghsa_and_counted_once_across_packages() -> None:
    payload = {"vulnerabilities": {
        "a": {"fixAvailable": False, "via": [{"source": 7, "url": "https://github.com/advisories/GHSA-aaaa-bbbb-cccc"}]},
        "b": {"fixAvailable": False, "via": [{"source": 7, "url": "https://github.com/advisories/GHSA-aaaa-bbbb-cccc"},
                                             "a"]},
    }}
    rows = audit.npm_advisories(payload)
    assert [row["id"] for row in rows] == ["GHSA-aaaa-bbbb-cccc"]


@pytest.mark.parametrize("payload", [{}, {"vulnerabilities": None}, {"dependencies": None}])
def test_incomplete_reports_fail_closed(payload: dict) -> None:
    assert audit.problems(payload, payload, {})


def test_auditor_status_and_payload_must_agree() -> None:
    circular = {"vulnerabilities": {"a": {"via": ["b"], "fixAvailable": False},
                                     "b": {"via": ["a"], "fixAvailable": False}}}
    assert audit.problems(pip_report(), circular, {}, npm_status=1)
    assert not audit.problems(pip_report(), npm_report(), {}, pip_status=0, npm_status=0)
    assert audit.problems(pip_report(), npm_report(), {}, pip_status=1)
    assert audit.problems(pip_report(), npm_report(), {}, npm_status=2)
    assert audit.problems({"dependencies": [{"skip_reason": "unavailable"}]}, npm_report(), {})
    assert audit.problems(pip_report(), {"error": {}, "vulnerabilities": {}}, {})
    assert audit.problems(pip_report(), {"vulnerabilities": {"demo": {"via": []}}}, {})
    assert audit.problems({"dependencies": [{"name": "pkg", "version": "1", "vulns": [{}]}]}, npm_report(), {})


def test_the_gate_runs_from_the_two_reports_and_says_which_line_failed(tmp_path, capsys) -> None:
    pip_json, npm_json = tmp_path / "pip.json", tmp_path / "npm.json"
    npm_json.write_text(json.dumps({"vulnerabilities": {}}), encoding="utf-8")
    pip_json.write_text(json.dumps(pip_report(("PYSEC-2026-9", "demo", False))), encoding="utf-8")
    assert audit.main(["--pip-json", str(pip_json), "--npm-json", str(npm_json)]) == 1
    assert "PYSEC-2026-9" in capsys.readouterr().out

    pip_json.write_text(json.dumps({"dependencies": []}), encoding="utf-8")
    assert audit.main(["--pip-json", str(pip_json), "--npm-json", str(npm_json)]) == 0


def test_the_audit_is_a_job_the_gate_needs() -> None:
    """A gate that ci-required does not need is a job that can fail without anything refusing the merge."""
    jobs = yaml.safe_load((REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))["jobs"]
    assert "dependency-audit" in jobs, "the audit job is gone"
    assert "dependency-audit" in jobs["ci-required"]["needs"]


def test_the_committed_record_is_a_list_this_gate_can_read() -> None:
    committed = json.loads((REPO / "configs" / "dependency-audit.json").read_text(encoding="utf-8"))
    assert isinstance(committed.get("recorded"), list)
    for entry in committed["recorded"]:
        assert {"ecosystem", "id", "package", "reason"} <= set(entry)
        assert entry["reason"].strip(), "a recorded advisory carries the reason it is recorded"
