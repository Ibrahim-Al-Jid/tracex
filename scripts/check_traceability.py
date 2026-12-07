"""Every Blueprint requirement has a traceability row, and every file that row names exists.

docs/requirements-traceability.md is the one place the design and the code meet: one row per requirement, naming the
module or the test file that proves it. It goes stale silently otherwise - a requirement added to the Blueprint with
no row, a row left behind by a rename, or a row that claims a proof it does not have.

    python scripts/check_traceability.py            exit 0 when the page holds together, 1 with one line per problem
    python scripts/check_traceability.py --verbose  also print every requirement and what its row names

The rules, one per failure:

  R1  every requirement in the Blueprint has exactly one row. The requirements are read from the register in
      TraceX_Blueprint/01-product.md and the traceability table in TraceX_Blueprint/08-delivery.md, plus the NFR line
      under that table, which is where NFR-007 is recorded.
  R2  no row names a requirement the Blueprint does not have.
  R3  every repository path a row names exists (a path is a backticked token that contains a "/").
  R4  every row states one of proved, partial or unproven, and a `proved` row names at least one test file: a TEST id
      on its own is a design mapping, not proof.
  R5  an `unproven` row names the gap ledger (a path whose file name ends in `gaps.md`) and no test file, so a row
      cannot claim a proof it does not have.

Stdlib only, no network, no backend install: this runs as its own CI job.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = Path("docs/requirements-traceability.md")
PRODUCT = Path("TraceX_Blueprint/01-product.md")
DELIVERY = Path("TraceX_Blueprint/08-delivery.md")

STATUSES = ("proved", "partial", "unproven")
COLUMNS = ("Requirement", "Story", "Task(s)", "Test(s)", "Status", "Proved by")

REQUIREMENT = re.compile(r"^\|\s*((?:REQ|NFR)-\d{3})\s*\|")
ANY_REQUIREMENT = re.compile(r"\b((?:REQ|NFR)-\d{3}(?:/\d{3})*)\b")
PATH_TOKEN = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./-]*$")


def _table_requirements(text: str) -> set[str]:
    """The requirement ids a Blueprint table declares, one per row."""
    return {m.group(1) for m in (REQUIREMENT.match(line) for line in text.splitlines()) if m}


def _prose_requirements(text: str) -> set[str]:
    """The ids on a line that starts a requirement, such as the delivery chapter's `NFR-001/007 -> TEST-012` line.

    One written id can declare two requirements: `NFR-001/007` is NFR-001 and NFR-007, so the shortened second number
    is expanded rather than lost.
    """
    found: set[str] = set()
    for line in text.splitlines():
        if REQUIREMENT.match(line):
            continue
        stripped = line.strip()
        if not stripped.startswith(("NFR-", "REQ-")):
            continue
        for group in ANY_REQUIREMENT.findall(stripped):
            family, numbers = group.split("-", 1)
            found.update(f"{family}-{number}" for number in numbers.split("/"))
    return found


def requirements(root: Path = ROOT) -> set[str]:
    """Every requirement the Blueprint declares, from the register and from the delivery chapter."""
    declared: set[str] = set()
    for relative in (PRODUCT, DELIVERY):
        path = root / relative
        if not path.is_file():
            raise SystemExit(f"{relative} is missing: this check reads the requirements from the Blueprint")
        text = path.read_text(encoding="utf-8")
        declared |= _table_requirements(text)
        declared |= _prose_requirements(text)
    return declared


def paths(cell: str) -> list[str]:
    """The repository paths a cell names: backticked tokens that contain a slash and are not a URL."""
    found: list[str] = []
    for token in re.findall(r"`([^`]+)`", cell):
        token = token.strip()
        if "/" not in token or "://" in token or not PATH_TOKEN.match(token):
            continue
        found.append(token)
    return found


def is_test_file(path: str) -> bool:
    """Whether a path is a test: a test directory, a *.test.* / *.spec.* file, or a test_*.py module."""
    lowered = path.lower()
    name = lowered.rsplit("/", 1)[-1]
    return ("/tests/" in lowered or "/e2e/" in lowered or ".test." in name or ".spec." in name
            or (name.startswith("test_") and name.endswith(".py")))


def rows(text: str) -> list[dict[str, str]]:
    """The traceability rows of the page, as cells keyed by column name. The header and separator are skipped."""
    parsed: list[dict[str, str]] = []
    for line in text.splitlines():
        match = REQUIREMENT.match(line)
        if not match:
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        parsed.append({"line": str(len(parsed) + 1), "cells": cells, "id": match.group(1),
                       **{name: (cells[i] if i < len(cells) else "") for i, name in enumerate(COLUMNS)}})
    return parsed


def check(root: Path = ROOT) -> list[str]:
    """Every problem the page has, as one line each. Empty means the page holds together."""
    problems: list[str] = []
    declared = requirements(root)
    page = root / DOC
    if not page.is_file():
        return [f"{DOC}: missing"]
    parsed = rows(page.read_text(encoding="utf-8"))
    seen: dict[str, int] = {}
    for row in parsed:
        requirement = row["id"]
        seen[requirement] = seen.get(requirement, 0) + 1
        if requirement not in declared:
            problems.append(f"{requirement}: a row for a requirement the Blueprint does not declare")
        if len(row["cells"]) < len(COLUMNS):
            problems.append(f"{requirement}: {len(row['cells'])} columns, expected {len(COLUMNS)} "
                            f"({', '.join(COLUMNS)})")
            continue
        status = row["Status"].lower()
        named = paths(row["Proved by"])
        tests = [path for path in named if is_test_file(path)]
        for path in named:
            if not (root / path).exists():
                problems.append(f"{requirement}: names {path}, which does not exist")
        if status not in STATUSES:
            problems.append(f"{requirement}: status {row['Status']!r} is not one of {', '.join(STATUSES)}")
        elif status == "proved" and not tests:
            problems.append(f"{requirement}: proved, but the row names no test file "
                            f"(a TEST id alone is a design mapping, not proof)")
        elif status == "unproven":
            if tests:
                problems.append(f"{requirement}: unproven, but the row names the test file {tests[0]}")
            if not any(path.rsplit("/", 1)[-1].endswith("gaps.md") for path in named):
                problems.append(f"{requirement}: unproven, so the row must name the gap ledger it is recorded in")
    for requirement in sorted(declared - set(seen)):
        problems.append(f"{requirement}: declared in the Blueprint and has no row")
    for requirement, count in sorted(seen.items()):
        if count > 1:
            problems.append(f"{requirement}: {count} rows, expected one")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="repository root (default: this checkout)")
    parser.add_argument("--verbose", action="store_true", help="print every requirement and what its row names")
    args = parser.parse_args(argv)
    problems = check(args.root)
    if args.verbose:
        page = (args.root / DOC).read_text(encoding="utf-8")
        for row in rows(page):
            print(f"{row['id']}: {row['Status']} {row['Proved by']}")
    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        print(f"{len(problems)} problem(s) in {DOC}", file=sys.stderr)
        return 1
    parsed = rows((args.root / DOC).read_text(encoding="utf-8"))
    print(f"{len(parsed)} rows, {len(requirements(args.root))} requirements in the Blueprint, 0 problems")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
