"""PR 4: the misconfiguration check (WK-026) and the trivy normaliser.

The unit cases run anywhere. The end-to-end case needs the sandbox and the trivy binary, which the worker image
installs, so it runs in the docker job and skips where the binary is absent.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from tests.test_dependency_scan import _coverage, _report, _run, needs_tools

from tracex.core.limits import load_limits, repo_root
from tracex.deterministic.catalog import load_registry
from tracex.deterministic.dispatch import runner as execution
from tracex.deterministic.dispatch.failure import ToolFailure
from tracex.deterministic.dispatch.normalizers import NORMALIZERS
from tracex.deterministic.dispatch.runner import ToolResult, run_registered_tool
from tracex.engine.stages.static import _unmapped_findings

REPO = repo_root()
TOOL = load_registry(REPO).tools["trivy"]

RAW = {"Results": [{
    "Target": "Dockerfile", "Class": "config", "Type": "dockerfile",
    "Misconfigurations": [
        {"ID": "DS-0002", "Title": "Image user should not be 'root'", "Severity": "HIGH", "Status": "FAIL",
         "Message": "Specify at least 1 USER command in Dockerfile with non-root user as argument",
         "CauseMetadata": {"StartLine": 5, "EndLine": 5,
                           "Code": {"Lines": [{"Number": 5, "Content": "USER root"}]}}},
        {"ID": "DS-0002", "Title": "Image user should not be 'root'", "Severity": "HIGH", "Status": "PASS"},
    ],
}]}


class _Started(Exception):
    """Raised where the sandbox would be started, so the request the dispatcher wrote can be read and nothing runs."""


def test_the_definition_is_what_the_registry_reads() -> None:
    reg = load_registry(REPO)
    assert not reg.errors
    tool = reg.tools["trivy"]
    assert tool["version"] == "0.77.0" and tool["target_mode"] == "source_tree"
    assert tool["ok_exit_codes"] == [0] and tool["output_file"] == "trivy.json"
    assert "rule_pack" not in tool  # the pack folder it used to name is gone with the compatibility layout
    assert tool["builtin_rules"] == {"trivy.dockerfile-root-user": "WK-026"}
    assert "--skip-check-update" in tool["argv"] and "--offline-scan" in tool["argv"]
    assert tool["binary"]["sha256"] == "c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6"


def test_registry_declares_the_misconfiguration_check_consistently() -> None:
    reg = load_registry(REPO)
    wk = reg.weaknesses["WK-026"]
    assert wk["capability_refs"] == ["CAP-WK-026-dockerfile-root-user"]
    assert wk["rule_refs"] == ["trivy.dockerfile-root-user"]
    cap = reg.capabilities["CAP-WK-026-dockerfile-root-user"]
    assert cap["tool_id"] == "trivy" and cap["support_state"] == "implemented"
    assert cap["tool_version"] == reg.tools["trivy"]["version"] == "0.77.0"
    assert cap["applicability"]["requires_any_file_named"] == ["Dockerfile"]
    for kind in ("positive", "clean"):
        assert (REPO / cap["fixtures"][kind]).is_dir()


def test_a_failing_check_is_a_finding_and_a_passing_one_is_not() -> None:
    _adapted = NORMALIZERS["trivy"](RAW, TOOL)
    observations, scanned = _adapted.observations, _adapted.scanned
    assert len(observations) == 1
    found = observations[0]
    assert found["rule_id"] == "trivy.dockerfile-root-user" and found["kind"] == "misconfiguration"
    assert found["locator"] == {"path": "Dockerfile", "start_line": 5, "end_line": 5}
    assert found["payload"]["check"] == "DS-0002" and found["payload"]["severity"] == "HIGH"
    assert scanned == []


def test_the_lines_the_check_read_never_reach_the_observation() -> None:
    _adapted = NORMALIZERS["trivy"](RAW, TOOL)
    observations, _ = _adapted.observations, _adapted.scanned
    blob = json.dumps(observations)
    assert "USER root" not in blob and "Specify at least 1 USER" not in blob


def test_a_check_with_no_capability_keeps_its_own_id_and_is_not_published() -> None:
    raw = {"Results": [{"Target": "Dockerfile", "Misconfigurations": [
        {"ID": "DS-0001", "Title": "Image tag is not pinned", "Severity": "HIGH", "Status": "FAIL",
         "CauseMetadata": {"StartLine": 2}}]}]}
    _adapted = NORMALIZERS["trivy"](raw, TOOL)
    observations, _ = _adapted.observations, _adapted.scanned
    assert observations[0]["rule_id"] == "trivy.ds-0001"  # unregistered: the pipeline drops it, never a finding
    reg = load_registry(REPO)
    assert "trivy.ds-0001" not in reg.rules


def test_output_that_is_not_a_report_is_a_tool_failure() -> None:
    with pytest.raises(ToolFailure):
        NORMALIZERS["trivy"]([], TOOL)
    with pytest.raises(ToolFailure):
        NORMALIZERS["trivy"]({"Results": [{"Misconfigurations": [{"ID": "DS-0002", "Status": "FAIL"}]}]}, TOOL)


def test_the_tree_is_the_target_and_an_empty_tree_is_skipped(tmp_path: Path, monkeypatch) -> None:
    reg = load_registry(REPO)
    seen: dict[str, object] = {}

    def fake_start(runner: Path, request_name: str) -> None:
        seen.update(json.loads(Path(request_name).read_text(encoding="utf-8")))
        raise _Started

    monkeypatch.setattr(execution, "_start_runner", fake_start)
    # The ignore file comes from the covered check now, so the call names the check it covers: one run, one config.
    covered = ["CAP-WK-026-dockerfile-root-user"]
    empty = run_registered_tool(reg, "trivy", tmp_path, tmp_path / "tools", load_limits(),
                                checks=covered)
    assert empty.status == "no_targets" and seen == {}
    (tmp_path / "Dockerfile").write_text("FROM python:3.12-slim\nUSER root\n", encoding="utf-8")
    with pytest.raises(_Started):
        run_registered_tool(reg, "trivy", tmp_path, tmp_path / "tools", load_limits(),
                            checks=covered)
    assert seen["targets"] is None and seen["tool_id"] == "trivy"


@needs_tools
def test_the_positive_fixture_finds_a_root_user_and_the_clean_one_does_not(fresh_db_url, tmp_path) -> None:
    eng, state = _run(fresh_db_url, tmp_path / "pos", REPO / "catalog/checks/CAP-WK-026-dockerfile-root-user/fixtures/positive")
    assert state == "completed"
    findings = [f for f in _report(eng)["findings"] if f["weakness_id"] == "WK-026"]
    assert findings and findings[0]["locator"]["path"] == "Dockerfile"
    # The line the check read, not zero: a reader opens the file at the line the finding names.
    assert findings[0]["locator"]["start_line"] == 5 and findings[0]["locator"]["end_line"] == 5
    assert findings[0]["validation_state"] == "needs_review"
    assert _coverage(eng)["CAP-WK-026-dockerfile-root-user"][0] == "executed"


def _result(observations: list[dict]) -> ToolResult:
    return ToolResult("trivy", "0.77.0", "ok", 1, 1, 1, observations=observations)


def test_findings_outside_registered_capabilities_are_disclosed_by_count_and_check_id() -> None:
    reg = load_registry(REPO)
    raw = {"Results": [{"Target": "Dockerfile", "Misconfigurations": [
        {"ID": "DS-0002", "Title": "Image user should not be 'root'", "Severity": "HIGH", "Status": "FAIL",
         "CauseMetadata": {"StartLine": 5}},
        {"ID": "DS-0029", "Title": "apt-get missing --no-install-recommends", "Severity": "HIGH", "Status": "FAIL",
         "CauseMetadata": {"StartLine": 3}},
        {"ID": "DS-0031", "Title": "Secrets passed via envs", "Severity": "CRITICAL", "Status": "FAIL",
         "CauseMetadata": {"StartLine": 4}},
    ]}]}
    _adapted = NORMALIZERS["trivy"](raw, TOOL)
    observations, _ = _adapted.observations, _adapted.scanned
    lines = _unmapped_findings([_result(observations)], reg)
    assert lines == ["trivy reported 2 finding(s) outside registered capabilities (DS-0029, DS-0031); "
                     "they are not published, and nothing about them is reviewed"]
    # Count and check ids only: no path, no line, no title, no severity.
    assert "Dockerfile" not in lines[0] and "3" not in lines[0].split("(")[0]


def test_a_run_where_every_finding_is_registered_says_nothing_extra() -> None:
    reg = load_registry(REPO)
    _adapted = NORMALIZERS["trivy"](RAW, TOOL)  # DS-0002 only, which a capability ships
    observations, _ = _adapted.observations, _adapted.scanned
    assert _unmapped_findings([_result(observations)], reg) == []


@needs_tools
def test_an_unmapped_check_is_disclosed_in_the_report_and_the_run_is_partial(fresh_db_url, tmp_path) -> None:
    eng, state = _run(fresh_db_url, tmp_path / "unmapped", REPO / "catalog/checks/CAP-WK-026-dockerfile-root-user/fixtures/unmapped")
    assert state == "partial"  # no lockfile in that fixture: a declared skip, plus the unmapped line
    report = _report(eng)
    assert [f for f in report["findings"] if f["weakness_id"] == "WK-026"]  # the shipped check still reports
    line = next(text for text in report["limitations"] if "outside registered capabilities" in text)
    assert "DS-0029" in line and "DS-0031" in line and "2 finding(s)" in line
    assert report["partial"] is True
