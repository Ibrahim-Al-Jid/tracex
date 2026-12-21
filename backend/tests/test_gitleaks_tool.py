"""Gitleaks as the fourth tool: the definition the registry reads, and the rule that a finding never carries a secret."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tracex.core.limits import load_limits
from tracex.deterministic.catalog import load_registry
from tracex.deterministic.dispatch import runner as execution
from tracex.deterministic.dispatch.failure import ToolFailure
from tracex.deterministic.dispatch.normalizers import NORMALIZERS
from tracex.deterministic.dispatch.runner import run_registered_tool

ROOT = Path(__file__).resolve().parents[2]

#: A shape gitleaks really emits, with the fields that must never leave the sandbox filled in.
RAW = [{
    "RuleID": "aws-access-token", "Description": "AWS Access Token", "File": "/work/src/app/settings.py",
    "StartLine": 12, "EndLine": 12, "StartColumn": 9, "EndColumn": 49,
    "Match": "aws_access_key_id = 'AKIAIOSFODNN7EXAMPLE'", "Secret": "AKIAIOSFODNN7EXAMPLE",
    "Author": "someone", "Email": "someone@example.test", "Commit": "0" * 40,
}]


def test_the_definition_is_what_the_registry_reads() -> None:
    reg = load_registry(ROOT)
    assert not reg.errors
    tool = reg.tools["gitleaks"]
    assert tool["version"] == "8.30.1"
    assert tool["target_mode"] == "source_tree"
    assert tool["ok_exit_codes"] == [0, 1]
    assert tool["profile"] == "static-offline"
    assert "--redact" in tool["argv"]
    assert tool["output_file"] == "gitleaks.json"


def test_a_finding_carries_a_path_a_rule_and_a_line_and_never_the_secret() -> None:
    _adapted = NORMALIZERS["gitleaks"](RAW, load_registry(ROOT).tools["gitleaks"])
    observations, scanned = _adapted.observations, _adapted.scanned
    assert len(observations) == 1
    found = observations[0]
    assert found["kind"] == "secret_match" and found["rule_id"] == "gitleaks.aws-access-token"
    assert found["locator"] == {"path": "app/settings.py", "start_line": 12, "end_line": 12}
    assert found["payload"] == {}
    # The whole observation, serialised: neither the secret, nor the matched line, nor the author reaches a report.
    blob = json.dumps(observations)
    for forbidden in ("AKIAIOSFODNN7EXAMPLE", "aws_access_key_id", "someone@example.test", "someone"):
        assert forbidden not in blob
    # Gitleaks reports what it found, not what it read. None is that statement; an empty list would say the tool
    # read nothing, and coverage would then count no files for a check that did run (ERR-01).
    assert scanned is None


def test_every_rule_it_reports_is_a_rule_the_registry_knows() -> None:
    """The id has to be the id a capability declares: an unprefixed one is unregistered, so the finding is dropped."""
    reg = load_registry(ROOT)
    raw = [dict(RAW[0]), dict(RAW[0], RuleID="generic-api-key", File="/work/src/app/.env", StartLine=2, EndLine=2)]
    _adapted = NORMALIZERS["gitleaks"](raw, reg.tools["gitleaks"])
    observations, _ = _adapted.observations, _adapted.scanned
    reported = {o["rule_id"] for o in observations}
    assert reported == {"gitleaks.aws-access-token", "gitleaks.generic-api-key"}
    assert reported <= set(reg.rules), f"unregistered rule ids: {reported - set(reg.rules)}"


def test_output_that_is_not_a_list_of_findings_is_a_tool_failure() -> None:
    with pytest.raises(ToolFailure):
        NORMALIZERS["gitleaks"]({"Results": []}, load_registry(ROOT).tools["gitleaks"])
    with pytest.raises(ToolFailure):
        NORMALIZERS["gitleaks"]([{"File": "a.py", "StartLine": 1}], load_registry(ROOT).tools["gitleaks"])


def test_a_source_tree_tool_is_not_started_on_an_empty_snapshot(tmp_path: Path, monkeypatch) -> None:
    reg = load_registry(ROOT)
    started: list[str] = []
    monkeypatch.setattr(execution, "_start_runner", lambda *a, **k: started.append("runner"))
    result = run_registered_tool(reg, "gitleaks", tmp_path, tmp_path / "tools", load_limits())
    assert result.status == "no_targets"
    assert started == []  # nothing was run for a tree with no files
