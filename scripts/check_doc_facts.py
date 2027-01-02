"""Fail when a page types a fact that another page owns.

Two classes of statement drift the moment they are copied, and both are checkable mechanically:

* a count that a generated file already carries. `docs/tree-facts.md` is generated from the tree, so a page that types
  the operation count, the capability or weakness count, the tool count or the size of the test tree is a second copy
  that goes stale the day the tree moves. The page's own rule is to link the figure rather than restate it.
* the state of a phase. `docs/blueprint/07-delivery.md` carries one row per item and the item rows are the truth, so a
  page that says a phase is delivered, built or not built is deciding something it does not own. The blueprint index
  used to carry a state column that disagreed with those rows in both directions.

Both rules are about *typing the fact*, not about being wrong: a correct number copied onto a second page is the same
defect as a stale one, because the next change to the tree updates one of them and not the other.

The check is deliberately narrow, and the exemptions are the point of it:

* `docs/tree-facts.md` owns the counts, `docs/security.md` publishes the same counts from the generated summary beside
  it, and `docs/blueprint/07-delivery.md` owns the phase states.
* `docs/records/` and `docs/adr/` are dated: a record says what was true on the day it was written, and an ADR says
  what was decided then. Their numbers are evidence, not claims about today.
* `CHANGELOG.md` is the same kind of document, one entry per change as it happened.

`--list` prints what it found instead of failing, which is how the allowlist below was built and how it shrinks: run it,
fix what it names, delete the entry.

Standard library only, and it reads the tree it is standing in, so it needs no install step.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TREE_FACTS = "docs/tree-facts.md"
DELIVERY = "docs/blueprint/07-delivery.md"

#: A dated document, or the page that owns the fact. A path prefix ending in `/` exempts the folder.
EXEMPT = (TREE_FACTS, DELIVERY, "docs/security.md", "CHANGELOG.md", "docs/records/", "docs/adr/")

#: Pages that may still type a count, each with the reason. This list only shrinks: an entry is a page that has not
#: been rewritten yet, not a page that is allowed to carry the fact.
ALLOWED: dict[str, str] = {}

#: The nouns `docs/tree-facts.md` carries a total for, and the pattern that types one. The pattern is deliberately about
#: the shape of the sentence ("78 capabilities", "68 operations") rather than about a particular number, so a stale copy
#: is caught as well as a fresh one.
FACTS: tuple[tuple[str, str], ...] = (
    ("the contract's operation count", r"\b\d+\s+operations?\b"),
    ("the capability count", r"\b\d+\s+capabilit(?:y|ies)\b"),
    ("the weakness count", r"\b\d+\s+weakness(?:es)?\b"),
    ("the tool count", r"\b\d+\s+tools?\b"),
    ("the size of the test tree", r"\b\d+\s+test (?:modules?|functions?)\b"),
)

#: A phase's state, in the words a summary uses. "Phase 3 is delivered" and "phase 4: not built" are the same claim.
PHASE_STATE = re.compile(
    r"\bphase\s+[1-4]\b[^.\n|]{0,80}?\b(delivered|built|not built|partly built|specified)\b", re.IGNORECASE
)


def documents() -> list[Path]:
    """Every Markdown file the rules read: the pages under `docs/` and the root README."""
    found = sorted((ROOT / "docs").rglob("*.md"))
    readme = ROOT / "README.md"
    if readme.is_file():
        found.append(readme)
    return found


def exempt(rel: str) -> bool:
    return rel in EXEMPT or any(rel.startswith(prefix) for prefix in EXEMPT if prefix.endswith("/"))


def problems(rel: str, text: str) -> list[str]:
    found: list[str] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        for fact, pattern in FACTS:
            for match in re.finditer(pattern, line):
                found.append(f"{rel}:{line_number}: types {fact} ({match.group(0)!r}); it is generated in {TREE_FACTS}")
        if rel != DELIVERY:
            for match in PHASE_STATE.finditer(line):
                found.append(
                    f"{rel}:{line_number}: states a phase's state ({match.group(0)!r}); "
                    f"{DELIVERY} owns it"
                )
    return found


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true", help="print what would fail instead of failing")
    args = parser.parse_args(argv[1:])

    failures: list[str] = []
    read = 0
    for path in documents():
        rel = path.relative_to(ROOT).as_posix()
        if exempt(rel):
            continue
        read += 1
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:  # pragma: no cover - a tree that cannot be read is a tree this check cannot judge
            failures.append(f"{rel}: cannot be read ({exc})")
            continue
        failures.extend(problems(rel, text))

    if args.list:
        for failure in failures:
            print(failure)
        print(f"{len(failures)} finding(s) across {read} page(s)")
        return 0
    if failures:
        for failure in failures:
            print(f"FAIL {failure}")
        print(f"{len(failures)} statement(s) typed a fact another page owns")
        return 1
    print(f"ok: {read} page(s) type no count {TREE_FACTS} carries and no phase state {DELIVERY} owns")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
