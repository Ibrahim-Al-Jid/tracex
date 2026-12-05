"""Fail when a test was skipped because a tool is missing from the CI environment.

    python scripts/check_skips.py FILE [FILE ...]

Each FILE holds the `SKIPPED [n] path:line: reason` lines that `pytest -rs` prints. Skips for a missing credential (live
provider, GitHub App and AWS tests) are expected in CI and are only counted. A skip whose reason names Semgrep,
OSV-Scanner or bubblewrap means the tool install in the job broke and the tests that need it silently did not run, so
that fails the job. A skip that names a tool and an API key is a credential skip and is allowed.
Prints the totals and exits 1 on a tool skip, 2 on an unreadable file.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

LINE = re.compile(r"^SKIPPED \[(\d+)\] (\S+?): (.*)$")
TOOL = re.compile(r"semgrep|osv-scanner|bubblewrap|bwrap|/tmp/sg", re.IGNORECASE)
CREDENTIAL = re.compile(r"API_KEY|credentials|AWS_REGION|SECRET_PREFIX|is not set", re.IGNORECASE)


def classify(reason: str) -> str:
    if CREDENTIAL.search(reason):
        return "credential"
    if TOOL.search(reason):
        return "tool"
    return "other"


def main(paths: list[str]) -> int:
    counts = {"credential": 0, "tool": 0, "other": 0}
    tool_lines: list[str] = []
    for path in paths:
        try:
            text = Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            print(f"cannot read {path}: {exc}", file=sys.stderr)
            return 2
        for line in text.splitlines():
            match = LINE.match(line.strip())
            if not match:
                continue
            kind = classify(match.group(3))
            counts[kind] += int(match.group(1))
            if kind == "tool":
                tool_lines.append(line.strip())
    total = sum(counts.values())
    print(f"skipped: {total} (credential {counts['credential']}, tool {counts['tool']}, other {counts['other']})")
    for line in tool_lines:
        print(f"TOOL SKIP: {line}")
    return 1 if counts["tool"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
