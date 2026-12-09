"""PR 3: the secrets check (WK-025) end to end, and the states a source-tree tool can be in.

The unit cases run anywhere. The two end-to-end cases need the sandbox and the gitleaks binary, which the worker image
installs, so they run in the docker job and skip where the binary is absent, like the semgrep cases.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import text
from tests.test_dependency_scan import _coverage, _report, _run, needs_tools

from tracex.core.limits import load_limits, repo_root
from tracex.deterministic.dispatch import runner as execution
from tracex.deterministic.dispatch.runner import run_registered_tool
from tracex.deterministic.catalog import load_registry

REPO = repo_root()


def _config_paths(eng):  # type: ignore[no-untyped-def]
    """Which config file each coverage record says the check ran with."""
    with eng.connect() as c:
        return {r.check_id: r.config_path
                for r in c.execute(text("SELECT check_id, config_path FROM coverage_records"))}


def test_registry_declares_the_secrets_checks_consistently() -> None:
    reg = load_registry()
    assert not reg.errors
    wk = reg.weaknesses["WK-025"]
    assert wk["capability_refs"] == ["CAP-WK-025-aws-access-token", "CAP-WK-025-generic-api-key"]
    assert wk["rule_refs"] == ["gitleaks.aws-access-token", "gitleaks.generic-api-key"]
    for cap_id, rule in (("CAP-WK-025-aws-access-token", "gitleaks.aws-access-token"),
                         ("CAP-WK-025-generic-api-key", "gitleaks.generic-api-key")):
        cap = reg.capabilities[cap_id]
        assert cap["weakness_id"] == "WK-025" and cap["tool_id"] == "gitleaks"
        # the support state is pinned where the promoted set is pinned, in test_validation_ceiling.py
        assert cap["rule_id"] == rule
        assert cap["tool_version"] == reg.tools["gitleaks"]["version"] == "8.30.1"
        assert reg.tools["gitleaks"]["builtin_rules"][rule] == "WK-025"
        for kind in ("positive", "clean"):
            assert (REPO / cap["fixtures"][kind]).is_dir(), f"{cap_id} has no {kind} fixture on disk"


class _Started(Exception):
    """Raised where the sandbox would be started, so the request the dispatcher wrote can be read and nothing runs."""


def test_the_tree_is_the_target_and_an_empty_tree_is_skipped(tmp_path: Path, monkeypatch) -> None:
    import json

    reg = load_registry()
    seen: dict[str, object] = {}

    def fake_start(runner: Path, request_name: str) -> None:
        seen.update(json.loads(Path(request_name).read_text(encoding="utf-8")))
        raise _Started

    monkeypatch.setattr(execution, "_start_runner", fake_start)
    # The config comes from the checks that run the tool, so they are named: without them the dispatcher refuses
    # rather than binding a file nobody declared.
    covered = ["CAP-WK-025-aws-access-token", "CAP-WK-025-generic-api-key"]
    empty = run_registered_tool(reg, "gitleaks", tmp_path, tmp_path / "tools", load_limits(),
                                checks=covered)
    assert empty.status == "no_targets" and seen == {}
    (tmp_path / "app.py").write_text("print('hi')\n", encoding="utf-8")
    with pytest.raises(_Started):
        run_registered_tool(reg, "gitleaks", tmp_path, tmp_path / "tools", load_limits(),
                            checks=covered)
    assert seen["targets"] is None and seen["tool_id"] == "gitleaks"


@needs_tools
def test_the_positive_fixture_finds_a_secret_and_never_carries_its_value(fresh_db_url, tmp_path) -> None:
    eng, state = _run(fresh_db_url, tmp_path / "pos", REPO / "catalog/checks/CAP-WK-025-aws-access-token/fixtures/positive")
    assert state == "completed"
    findings = [f for f in _report(eng)["findings"] if f["weakness_id"] == "WK-025"]
    assert findings and findings[0]["locator"]["path"] == "settings.py"
    # The line the tool read, not zero: a reader opens the file at the line the finding names.
    assert findings[0]["locator"]["start_line"] == 5 and findings[0]["locator"]["end_line"] == 5
    # The capability is supported and every predicate passes, so the finding publishes at the E3 ceiling.
    assert findings[0]["validation_state"] == "validated"
    assert "AKIAQZ7X4LMN2PQRSTUV" not in _report(eng).__str__()
    # The config the sandbox bound is the check's own file, and the run's coverage says which one: resolved from
    # the record that ships it, not from a shared path, and written on the record rather than only hashed into a
    # digest.
    assert _config_paths(eng)["CAP-WK-025-aws-access-token"] == (
        "catalog/checks/CAP-WK-025-aws-access-token/rules/gitleaks.toml")
    assert _config_paths(eng)["CAP-WK-001-express-session"] is None  # a tool that reads no config records none


@needs_tools
def test_the_clean_fixture_finds_nothing(fresh_db_url, tmp_path) -> None:
    eng, state = _run(fresh_db_url, tmp_path / "clean", REPO / "catalog/checks/CAP-WK-025-aws-access-token/fixtures/clean")
    assert state == "completed"
    assert [f for f in _report(eng)["findings"] if f["weakness_id"] == "WK-025"] == []
    assert _coverage(eng)["CAP-WK-025-aws-access-token"][0] == "executed"


@needs_tools
def test_a_finding_in_a_tree_whose_lockfile_the_tool_cannot_parse_is_reported_and_the_run_is_partial(fresh_db_url, tmp_path) -> None:
    """The partial path, on its own fixture: a check that genuinely fails and a real finding in the same run."""
    eng, state = _run(fresh_db_url, tmp_path / "partial", REPO / "catalog/checks/CAP-WK-025-aws-access-token/fixtures/partial")
    assert state == "partial"
    report = _report(eng)
    findings = [f for f in report["findings"] if f["weakness_id"] == "WK-025"]
    assert findings and findings[0]["locator"]["path"] == "settings.py"
    # The gap is the failed check itself, named in the limitations with the tool's own reason. It is not a declared
    # skip: the lockfile is there, the tool could not read it, and a run that hid that would claim coverage it lacks.
    assert any("check CAP-WK-002-npm-lockfile did not run" in text for text in report["limitations"])
    assert _coverage(eng)["CAP-WK-002-npm-lockfile"][0] == "failed"
    assert "AKIAQZ7X4LMN2PQRSTUV" not in str(report)
