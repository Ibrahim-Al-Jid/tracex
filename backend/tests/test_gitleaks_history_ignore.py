"""The history-range exception for the two fine-grained-token fixtures, held to exactly what it covers.

`8bcfd55c` introduced both fixtures with a synthetic value in the shape the rule matches; `a7765f6d` reshaped them to
what the check exists to find, so the working tree is clean and the branch's history is not. `.gitleaksignore` carries
one fingerprint per finding - commit, file, rule and line - and nothing else, so both files stay scanned in every other
commit.

The second test is the one that matters: it proves the entries do the work. The scan finds exactly those two findings
with the file moved aside and none with it in place, so an ignore file that nothing reads, or one that stopped matching,
fails here instead of quietly passing.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from tests.tool_requirements import DEFAULT_TOOL_ROOT, tool_reason

from tracex.core.limits import repo_root

ROOT = repo_root()
IGNORE = ROOT / ".gitleaksignore"
CONFIG = ROOT / ".gitleaks.toml"
TOOL_ROOT = Path(os.environ.get("TRACEX_ANALYZER_TOOL_ROOT", str(DEFAULT_TOOL_ROOT)))
BINARY = TOOL_ROOT / "bin" / "gitleaks"

#: The commit that introduced the two fixtures, and the two findings gitleaks reports in it. A fingerprint is
#: commit:file:rule:line, so each entry covers one finding in one commit and nothing else.
INTRODUCED_IN = "8bcfd55c3a5a9891af715879fa33ce22466466dc"
# History findings include the commit; gitleaks dir scans the working tree and has no commit, so its fingerprint is file:rule:line.
FINGERPRINTS = {
    f"{INTRODUCED_IN}:catalog/checks/CAP-WK-036-github-fine-grained-pat/fixtures/partial/settings.py"
    ":github-fine-grained-pat:3",
    f"{INTRODUCED_IN}:catalog/checks/CAP-WK-036-github-fine-grained-pat/fixtures/positive/settings.py"
    ":github-fine-grained-pat:4",
    "78c61cd5edd0f535d58e58244b2e2e8cd4290cda:backend/tests/test_revoked_connection_default.py:generic-api-key:12",
    "78c61cd5edd0f535d58e58244b2e2e8cd4290cda:backend/tests/test_revoked_connection_default.py:generic-api-key:32",
    "78c61cd5edd0f535d58e58244b2e2e8cd4290cda:backend/tests/test_unc13_verify_retry.py:generic-api-key:17",
    "41f3258770f19bc7c55356bb6a06dc5b345b3b16:backend/tests/test_unkeyed_mutation_retries.py:generic-api-key:39",
    'c29fba10fd58f24a0a763c102d5cf74020326713:backend/tests/test_aws_secret_store.py:generic-api-key:202',
    'backend/tests/test_aws_secret_store.py:generic-api-key:210',
}


def _entries() -> list[str]:
    return [line.strip() for line in IGNORE.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")]


def test_the_ignore_file_holds_exactly_the_declared_fingerprints_and_nothing_else() -> None:
    """A later entry that widens this to a path, a rule or a whole file has to fail here rather than pass review."""
    assert set(_entries()) == FINGERPRINTS
    assert len(_entries()) == len(FINGERPRINTS)  # no duplicate line hiding a second finding
    for entry in _entries():
        parts = entry.split(":")
        assert len(parts) in (3, 4), entry  # working-tree file:rule:line or history commit:file:rule:line
        file_path, rule, line = parts[-3:]
        assert file_path and rule and line.isdigit(), entry
        assert not any(char in entry for char in "*?[]"), entry
        assert Path(file_path).suffix, entry  # a file, not a bare directory
        if len(parts) == 4:
            commit = parts[0]
            assert len(commit) == 40 and all(char in "0123456789abcdef" for char in commit), entry


def _scan(ignore_aside: bool, tmp_path: Path) -> int:
    """Findings gitleaks reports over the one commit that introduced the fixtures, with or without the ignore file."""
    report = tmp_path / f"report-{ignore_aside}.json"
    keep = tmp_path / "gitleaksignore.keep"
    moved = False
    if ignore_aside:
        shutil.move(str(IGNORE), str(keep))
        moved = True
    try:
        subprocess.run([str(BINARY), "git", str(ROOT), "--config", str(CONFIG), "--redact", "--no-banner",
                        "--log-opts", f"{INTRODUCED_IN}~1..{INTRODUCED_IN}", "--report-format", "json",
                        "--report-path", str(report), "--gitleaks-ignore-path", str(ROOT)],
                       check=False, capture_output=True, cwd=ROOT)
    finally:
        if moved:
            shutil.move(str(keep), str(IGNORE))
    if not report.exists() or report.stat().st_size == 0:
        return 0
    return len(json.loads(report.read_text(encoding="utf-8")))


@pytest.mark.skipif(condition=bool(tool_reason("gitleaks")), reason=tool_reason("gitleaks") or "")
def test_the_entries_are_what_makes_the_scan_clean(tmp_path: Path) -> None:
    """With the file aside the scan finds exactly those two; with it in place it finds none."""
    assert _scan(ignore_aside=True, tmp_path=tmp_path) == 2
    assert _scan(ignore_aside=False, tmp_path=tmp_path) == 0
