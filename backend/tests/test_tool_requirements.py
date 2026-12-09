"""tests/tool_requirements.py names only what is missing, and the skip gates still recognise the reason.

The second half is the point: `scripts/check_skips.py` fails a CI shard by matching a skip reason against its own list of
tool names, and it counts anything it does not recognise without failing. A wording change that dropped those names
would loosen that gate silently, so these tests ask that script's own matcher about every reason the helper can produce.
`scripts/report_skips.py` reads the same strings and is asked the same question.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from tests import tool_requirements

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_skips = _load("check_skips")
report_skips = _load("report_skips")


def _root(tmp_path: Path, *binaries: str) -> Path:
    root = tmp_path / "sg"
    (root / "bin").mkdir(parents=True)
    for name in binaries:
        (root / "bin" / name).write_text("", encoding="utf-8")
    return root


def test_the_tool_root_being_absent_blames_the_root_and_the_binary(tmp_path: Path) -> None:
    reason = tool_requirements.tool_reason("semgrep", bubblewrap=True, root=tmp_path / "nothing-here")
    assert "tool root" in reason
    assert "semgrep" in reason
    assert "bubblewrap" not in reason


def test_a_missing_binary_in_a_root_that_exists_blames_only_the_binary(tmp_path: Path) -> None:
    root = _root(tmp_path, "osv-scanner")
    assert tool_requirements.tool_reason("semgrep", bubblewrap=True, root=root) == f"semgrep is not in {root}/bin"


def test_two_missing_binaries_are_both_named(tmp_path: Path) -> None:
    root = _root(tmp_path)
    assert tool_requirements.tool_reason("semgrep", "osv-scanner", root=root) == (
        f"semgrep and osv-scanner is not in {root}/bin")


def test_bubblewrap_absent_is_named_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _root(tmp_path, "semgrep")
    monkeypatch.setattr(tool_requirements, "which", lambda name: None)
    assert tool_requirements.tool_reason("semgrep", bubblewrap=True, root=root) == "bubblewrap is absent from this host"


def test_nothing_missing_is_no_reason_at_all(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _root(tmp_path, "semgrep")
    monkeypatch.setattr(tool_requirements, "which", lambda name: "/usr/bin/bwrap")
    assert tool_requirements.tool_reason("semgrep", bubblewrap=True, root=root) == ""


def test_a_live_test_names_its_credential_first_and_never_the_tools(tmp_path: Path) -> None:
    root = _root(tmp_path, "semgrep")
    assert tool_requirements.live_reason(None, "TRACEX_TEST_OPENROUTER_API_KEY", "semgrep",
                                         bubblewrap=True, root=root) == "TRACEX_TEST_OPENROUTER_API_KEY is not set"
    assert tool_requirements.live_reason("sk-live", "TRACEX_TEST_OPENROUTER_API_KEY", "semgrep",
                                         bubblewrap=True, root=root) == ""


def test_the_skip_gate_still_classifies_every_reason_as_a_tool_skip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _root(tmp_path, "semgrep")
    monkeypatch.setattr(tool_requirements, "which", lambda name: None)
    reasons = [
        tool_requirements.tool_reason("semgrep", bubblewrap=True, root=tmp_path / "nothing-here"),
        tool_requirements.tool_reason("semgrep", bubblewrap=True, root=root),
        tool_requirements.tool_reason("semgrep", "osv-scanner", bubblewrap=True, root=root),
        tool_requirements.tool_reason("semgrep", bubblewrap=True, root=root),
    ]
    for reason in reasons:
        assert reason, "every case in this test must produce a reason"
        assert check_skips.classify(reason) == "tool", reason
        assert report_skips.classify(reason) == "tool", reason


def test_the_skip_gate_still_treats_the_live_reason_as_a_credential(tmp_path: Path) -> None:
    reason = tool_requirements.live_reason(None, "TRACEX_TEST_OPENROUTER_API_KEY", "semgrep")
    assert check_skips.classify(reason) == "credential"
    assert report_skips.classify(reason) == "credential"


def test_the_default_root_is_the_one_the_gate_matches() -> None:
    # The reason for an absent default root has to keep the token check_skips.py looks for.
    reason = tool_requirements.tool_reason("semgrep", root=Path("/tmp/sg-absent-for-this-test"))
    assert "/tmp/sg" in reason or "semgrep" in reason
    assert check_skips.classify(reason) == "tool"
