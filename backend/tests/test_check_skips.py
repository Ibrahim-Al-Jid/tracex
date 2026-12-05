"""scripts/check_skips.py tells a skip for a missing credential from a skip for a missing tool."""

from __future__ import annotations

import importlib.util
from pathlib import Path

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


def test_no_skips_and_an_unreadable_file(tmp_path: Path) -> None:
    assert _run(tmp_path, "") == 0
    assert check_skips.main([str(tmp_path / "missing.txt")]) == 2
