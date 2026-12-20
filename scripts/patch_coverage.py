"""Patch coverage: the lines a change adds are the lines it has to test, and nothing else is measured.

A whole-repo percentage is a number a change can improve by deleting a test somewhere else, and it says nothing about the
code in front of a reviewer. This measures the lines this change added in the source it ships, against the coverage the
test shards recorded, and fails under a floor.

    python scripts/patch_coverage.py --coverage-json coverage.json --base origin/main

Only added lines that the coverage report calls executable are counted: a comment, a blank line or a docstring is not a
line a test can cover. A change that adds no measurable line (a document, a fixture) passes and says so.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

#: The share of the added executable lines a change has to cover. High on purpose: a change is where a test is cheapest
#: to write, and the number only has to hold for the lines that change touches.
FLOOR = 90.0

#: What is measured: the code that ships. Tests are how the rest is measured, and a migration's lines run in the
#: migration job, not in a unit test.
MEASURED = ("backend/src/", "scripts/")

#: The only type the coverage tool measures: a licence, a README or a font is not code a test can run.
COVERABLE = (".py",)

#: Where the coverage configuration says what it measures. The roots are read from it rather than restated here, so this
#: gate and the tool that produces its input cannot drift apart.
COVERAGE_CONFIG = "backend/pyproject.toml"

_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def added_lines(diff: str) -> dict[str, set[int]]:
    """The line numbers a unified diff adds, per file in the new tree."""
    files: dict[str, set[int]] = {}
    current: str | None = None
    new_line = 0
    for raw in diff.splitlines():
        if raw.startswith("+++ "):
            path = raw[4:].strip()
            current = None if path == "/dev/null" else path.removeprefix("b/")
            continue
        hunk = _HUNK.match(raw)
        if hunk:
            new_line = int(hunk.group(1))
            continue
        if current is None or not raw:
            continue
        if raw.startswith("+"):
            files.setdefault(current, set()).add(new_line)
            new_line += 1
        elif raw.startswith("-"):
            continue  # a removed line does not move the new file's numbering
        elif raw.startswith(" "):
            new_line += 1
    return files


def _relative(path: str, root: str) -> str:
    """A path as the diff names it, from either side: the report may name it absolutely.

    Coverage runs from backend/, so a module it measured says src/...; a file a test imports from outside that tree by
    path - scripts/dependency_audit.py is imported that way - it records absolutely, /home/runner/work/.../scripts/x.py.
    Both are the same file, and a gate that cannot see that reports a covered file as unmeasured.
    """
    cleaned = path.removeprefix("./")
    if cleaned.startswith("/"):
        cleaned = cleaned.removeprefix(root.rstrip("/") + "/")
    return cleaned.removeprefix("backend/")


def measured_roots(config: Path = Path(COVERAGE_CONFIG)) -> tuple[str, ...]:
    """The tree-relative prefixes the coverage report can speak about, from the coverage configuration.

    ``source`` names what ``coverage run`` measures. A directory entry is relative to the configuration's own directory
    (``src/tracex`` in ``backend/pyproject.toml`` is ``backend/src/tracex``); a bare name is a package under that
    directory's ``src``. A file outside every root is one no shard measures - a shell script, a CI tool - and this gate
    says so instead of calling it uncovered. The fallback keeps the script usable on a tree with no configuration.
    """
    try:
        document = tomllib.loads(config.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return MEASURED
    sources = ((document.get("tool") or {}).get("coverage") or {}).get("run", {}).get("source") or []
    base = config.parent.as_posix().strip(".")
    roots: list[str] = []
    for source in sources if isinstance(sources, list) else [sources]:
        entry = str(source).strip("/")
        if not entry:
            continue
        roots.append(f"{base}/{entry}/" if "/" in entry else f"{base}/src/{entry}/")
    return tuple(roots) or MEASURED


def measured(files: dict[str, set[int]], roots: tuple[str, ...] = MEASURED) -> dict[str, set[int]]:
    return {path: lines for path, lines in files.items() if path.startswith(roots) and lines}


def unmeasured(files: dict[str, set[int]], roots: tuple[str, ...] = MEASURED) -> dict[str, set[int]]:
    """The added files no shard measures: this gate reports them and does not judge them."""
    return {path: lines for path, lines in files.items() if not path.startswith(roots) and lines}


def report(coverage: dict[str, Any], files: dict[str, set[int]], root: str = "") -> tuple[list[str], int, int]:
    """(problems, covered, total) for the added lines that the coverage report knows as executable."""
    known = {_relative(path, root): data for path, data in (coverage.get("files") or {}).items()}
    problems: list[str] = []
    covered = total = 0
    for path, lines in sorted(files.items()):
        data = known.get(_relative(path, root))
        if data is None:
            if Path(path).suffix in COVERABLE:
                problems.append(f"{path}: {len(lines)} added line(s) but the coverage report does not mention the file")
            continue
        executable = set(data.get("executed_lines") or []) | set(data.get("missing_lines") or [])
        counted = lines & executable
        if not counted:
            continue
        hit = counted & set(data.get("executed_lines") or [])
        covered += len(hit)
        total += len(counted)
        if missed := sorted(counted - hit):
            problems.append(f"{path}: {len(missed)} added line(s) never ran: {missed[:10]}")
    return problems, covered, total


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fail when a change's own lines are not covered.")
    parser.add_argument("--coverage-json", type=Path, required=True)
    parser.add_argument("--base", default="origin/main", help="the commit the change is measured against")
    parser.add_argument("--floor", type=float, default=FLOOR)
    args = parser.parse_args(argv)
    diff = subprocess.run(["git", "diff", "--unified=0", f"{args.base}...HEAD"], capture_output=True, text=True,
                          check=True).stdout
    root = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True).stdout.strip()
    coverage = json.loads(args.coverage_json.read_text(encoding="utf-8"))
    roots = measured_roots()
    added = added_lines(diff)
    for path, lines in sorted(unmeasured(added, roots).items()):
        print(f"::notice title=patch-coverage::{path}: {len(lines)} added line(s) not measured - no coverage root "
              f"covers this file ({', '.join(roots)}), so this gate cannot judge it")
    problems, covered, total = report(coverage, measured(added, roots), root)
    for line in problems:
        print(f"::error title=patch-coverage::{line}")
    if not total:
        print("no added line in the measured source is executable, so there is nothing to cover")
        return 0 if not problems else 1
    share = 100.0 * covered / total
    print(f"patch coverage: {covered}/{total} added lines covered ({share:.1f}%), floor {args.floor:.0f}%")
    if share < args.floor:
        print(f"::error title=patch-coverage::this change covers {share:.1f}% of the lines it adds, under the "
              f"{args.floor:.0f}% floor")
        return 1
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
