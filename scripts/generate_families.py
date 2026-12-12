"""Generate `catalog/families.json` from the weakness records, which declare the family they are judged by.

The file used to be hand-maintained and the record carried a `family` nothing read, so the two could disagree with no
error: 48 of 50 records named a different value, because a category and an adjudication family are different
vocabularies. The record is the source now, and this script writes the whole published table from it - the family
descriptions and the note included, which live in `tracex.deterministic.families` so that a deleted file can be
regenerated rather than reported missing.

    python scripts/generate_families.py            write the file from the records
    python scripts/generate_families.py --check    exit 1 when the committed file and the records disagree

It deliberately does not import `tracex.deterministic.adjudicate.validation`. That module loads the published table at
import time and refuses to load one that disagrees with the records, which would make this script die in exactly the
state it exists to repair: change a record's family and the tool that fixes the file would be the first thing to fail.
Everything it needs is side-effect free - the vocabulary from `deterministic/families.py`, the records from disk.

The output is deterministic: the descriptions and the note come from code, the mapping is sorted by weakness id, so
`--check` can compare the committed file byte for byte.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "src"))

from tracex.core.limits import repo_root  # noqa: E402 - the path above has to come first
from tracex.deterministic.families import DOCUMENT_VERSION, FAMILY_DESCRIPTIONS, NOTE  # noqa: E402

#: Where the published table and the records live, relative to the repository root.
FAMILIES_FILE = Path("catalog/families.json")
WEAKNESSES_DIR = Path("catalog/weaknesses")


class CannotGenerate(RuntimeError):
    """A record that cannot be read, or one that names a family no predicate implements."""


def mapping(root: Path | None = None) -> dict[str, str]:
    """Which family each weakness record declares."""
    base = root or repo_root()
    directory = base / WEAKNESSES_DIR
    if not directory.is_dir():
        raise CannotGenerate(f"{WEAKNESSES_DIR.as_posix()} is missing from {base}")
    found: dict[str, str] = {}
    for path in sorted(directory.glob("*.json")):
        try:
            record: Any = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise CannotGenerate(f"{WEAKNESSES_DIR.as_posix()}/{path.name}: {exc}") from exc
        weakness_id = record.get("id") if isinstance(record, dict) else None
        family = record.get("family") if isinstance(record, dict) else None
        if not isinstance(weakness_id, str):
            raise CannotGenerate(f"{WEAKNESSES_DIR.as_posix()}/{path.name}: no id")
        if not isinstance(family, str) or family not in FAMILY_DESCRIPTIONS:
            raise CannotGenerate(
                f"{weakness_id}: family {family!r} is not one of {', '.join(FAMILY_DESCRIPTIONS)}")
        found[weakness_id] = family
    if not found:
        raise CannotGenerate(f"{WEAKNESSES_DIR.as_posix()}: no weakness record declares a family")
    return found


def document(root: Path | None = None) -> dict[str, Any]:
    """The published table the records imply."""
    return {
        "version": DOCUMENT_VERSION,
        "note": NOTE,
        "families": {name: FAMILY_DESCRIPTIONS[name] for name in sorted(FAMILY_DESCRIPTIONS)},
        "weaknesses": dict(sorted(mapping(root).items())),
    }


def rendered(root: Path | None = None) -> str:
    return json.dumps(document(root), indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Keep catalog/families.json generated from the weakness records.")
    parser.add_argument("--check", action="store_true", help="fail when the committed file is out of date")
    args = parser.parse_args(argv)
    base = repo_root()
    path = base / FAMILIES_FILE
    try:
        wanted = rendered(base)
    except CannotGenerate as exc:
        print(f"::error title=families::{exc}")
        return 1
    try:
        current = path.read_text(encoding="utf-8")
    except OSError:
        current = None
    if wanted == current:
        print(f"{FAMILIES_FILE.as_posix()} matches the {len(document(base)['weaknesses'])} weakness records")
        return 0
    if args.check:
        print(f"::error title=families::{FAMILIES_FILE.as_posix()} is out of date with the weakness records; run "
              f"python scripts/generate_families.py")
        return 1
    path.write_text(wanted, encoding="utf-8")
    print(f"wrote {FAMILIES_FILE.as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
