"""scripts/check_skips.py tells a skip for a missing credential from a skip for a missing tool, and fails one for a
reason nothing has classified."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location("check_skips", Path(__file__).resolve().parents[2] / "scripts" / "check_skips.py")
assert SPEC and SPEC.loader
check_skips = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_skips)


def _run(tmp_path: Path, text: str) -> int:
    f = tmp_path / "skipped.txt"
    f.write_text(text, encoding="utf-8")
    return int(check_skips.main([str(f)]))


def test_credential_skips_pass(tmp_path: Path) -> None:
    lines = "SKIPPED [2] tests/a.py:1: OPENAI_API_KEY is not set\nSKIPPED [1] tests/b.py:2: live GitHub credentials not set\n"
    assert _run(tmp_path, lines) == 0


def test_a_tool_and_key_skip_is_a_credential_skip(tmp_path: Path) -> None:
    reason = "needs a TRACEX_TEST_<PROVIDER>_API_KEY, semgrep at the analyzer tool root and bubblewrap"
    assert _run(tmp_path, f"SKIPPED [3] tests/r.py:61: {reason}\n") == 0


def test_a_missing_tool_fails(tmp_path: Path) -> None:
    assert _run(tmp_path, "SKIPPED [4] tests/p.py:12: needs semgrep at /tmp/sg and bubblewrap\n") == 1
    assert _run(tmp_path, "SKIPPED [1] tests/d.py:3: needs osv-scanner at /tmp/sg/bin/osv-scanner and bubblewrap\n") == 1


def test_the_gate_uses_the_reports_class_and_no_list_of_its_own(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # The credential reason the gate used to file under "other" because its own pattern list lacked TRACEX_LIVE_*.
    assert _run(tmp_path, "SKIPPED [1] tests/g.py:52: needs TRACEX_LIVE_GITHUB_APP_ID, "
                          "TRACEX_LIVE_GITHUB_INSTALLATION_ID and TRACEX_LIVE_GITHUB_KEY_FILE\n") == 0
    assert "credential 1, tool 0, other 0" in capsys.readouterr().out
    # A tool the old list did not name either (gitleaks, trivy) fails, because the report's tool pattern names it.
    assert _run(tmp_path, "SKIPPED [2] tests/t.py:7: trivy is not installed\n") == 1
    # A platform reason is a property of the host, is counted as "other", and passes.
    assert _run(tmp_path, "SKIPPED [1] tests/w.py:1: requires Linux and a POSIX shell\n") == 0
    assert "other 1" in capsys.readouterr().out


def test_a_reason_nobody_has_classed_fails_the_gate(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # It exited 0 until this rule changed: an unclassified reason was counted as "other" and passed. A reason nothing
    # matches is the shape of a tool whose wording no pattern names, which is how gitleaks and trivy skips passed, so it
    # now fails the way a tool skip does and the reason is printed with the line that carried it.
    reason = "the fixture server was not reachable in time"
    assert _run(tmp_path, f"SKIPPED [2] tests/u.py:5: {reason}\n") == 1
    out = capsys.readouterr().out
    assert "skipped: 2 (credential 0, tool 0, other 0, unexplained 2)" in out
    assert f"UNEXPLAINED SKIP: SKIPPED [2] tests/u.py:5: {reason}" in out


def test_no_skips_and_an_unreadable_file(tmp_path: Path) -> None:
    assert _run(tmp_path, "") == 0
    assert check_skips.main([str(tmp_path / "missing.txt")]) == 2
