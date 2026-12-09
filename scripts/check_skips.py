"""Fail when a test was skipped because a tool is missing from the CI environment.

    python scripts/check_skips.py FILE [FILE ...]

Each FILE holds the `SKIPPED [n] path:line: reason` lines that `pytest -rs` prints. A skip whose reason names a tool the
job installs means the tool install broke and the tests that need it silently did not run, so that fails the job. Skips
for a missing credential (live provider, GitHub App and AWS tests) are expected in CI and are only counted.

The class of a reason is `scripts/report_skips.py`'s, read from that module rather than kept here. The gate and the
report read the same skip lines, and a second copy of the patterns is how the gate came to file one credential skip under
"other" while the report called it a credential (docs/testing/skip-guards.md). A `tool` class fails the job; credential,
platform, version and unexplained are counted and pass, with the last three counted as "other" on the gate's own line.
Prints the totals and exits 1 on a tool skip, 2 on an unreadable file.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

#: The classes this gate counts. `tool` fails the job; the other four pass, so the three that are not credential are
#: counted as "other" on the printed line.
COUNTED = ("credential", "tool", "other")


def _report_skips():
    """`scripts/report_skips.py`, loaded by path: this file is run as a script and imported by a test, and neither puts
    `scripts/` on `sys.path`."""
    path = Path(__file__).resolve().with_name("report_skips.py")
    spec = importlib.util.spec_from_file_location("report_skips_for_the_gate", path)
    if spec is None or spec.loader is None:  # pragma: no cover - a sibling that cannot be loaded is a broken checkout
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


report_skips = _report_skips()
LINE = report_skips.LINE


def classify(reason: str) -> str:
    """The reason's class, from the one classifier both scripts use."""
    return report_skips.classify(reason)


def _counted(kind: str) -> str:
    """`credential` and `tool` are counted as themselves; platform, version and unexplained are counted as "other"."""
    return kind if kind in ("credential", "tool") else "other"


def main(paths: list[str]) -> int:
    counts = dict.fromkeys(COUNTED, 0)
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
            kind = _counted(classify(match.group(3)))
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
