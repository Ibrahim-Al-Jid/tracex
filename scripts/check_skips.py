"""Fail when a test was skipped for a reason the job cannot account for.

    python scripts/check_skips.py FILE [FILE ...]

Each FILE holds the `SKIPPED [n] path:line: reason` lines that `pytest -rs` prints. The class of a reason is
`scripts/report_skips.py`'s, read from that module rather than kept here. The gate and the report read the same skip
lines, and a second copy of the patterns is how the gate came to file one credential skip under "other" while the report
called it a credential (docs/testing/skip-guards.md).

Two classes fail the job. `tool` means the tool install broke and the tests that need it silently did not run. `unexplained`
means nothing classified the reason, so the gate cannot say whether a tool is what was missing: that is the shape of a
fifth tool whose wording no pattern names, and counting it as "other" and passing is how the gate went quiet about
gitleaks and trivy (docs/records/ci-failures/2026-12-07-tool-tests-that-never-ran.md). Credential skips are expected in
CI, and platform and version skips are properties of the host, so those three are counted and pass, with platform and
version counted as "other" on the printed line.
Prints the totals and exits 1 on a tool or unexplained skip, 2 on an unreadable file.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

#: The classes this gate counts. `tool` and `unexplained` fail the job; `credential` passes, and so do `platform` and
#: `version`, counted together as "other".
COUNTED = ("credential", "tool", "other", "unexplained")
FAILING = ("tool", "unexplained")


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
    """`credential`, `tool` and `unexplained` are counted as themselves; platform and version are counted as "other"."""
    return kind if kind in ("credential", "tool", "unexplained") else "other"


def main(paths: list[str]) -> int:
    counts = dict.fromkeys(COUNTED, 0)
    printed: list[tuple[str, str]] = []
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
            if kind in FAILING:
                printed.append((kind, line.strip()))
    total = sum(counts.values())
    print(f"skipped: {total} (credential {counts['credential']}, tool {counts['tool']}, "
          f"other {counts['other']}, unexplained {counts['unexplained']})")
    for kind, line in printed:
        print(f"{kind.upper()} SKIP: {line}")
    return 1 if any(counts[kind] for kind in FAILING) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
