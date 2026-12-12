"""Generate `catalog/families.json` from the weakness records, which declare the family they are judged by.

The file used to be hand-maintained and the record carried a `family` nothing read, so the two could disagree with no
error: 48 of 50 records named a different value, because a category and an adjudication family are different
vocabularies. The record is the source now. The file keeps the two things a reader needs - the family definitions, which
are policy and stay hand-written, and a mirror of the mapping, which is generated here - and this script is what keeps
the mirror honest.

    python scripts/generate_families.py            write the file from the records
    python scripts/generate_families.py --check    exit 1 when the committed file and the records disagree

It reads the weakness records the catalogue validates, not a second reader of the same files, so a record whose family
is missing or unknown fails here for the reason it fails in the pipeline. The output is deterministic - version, note and
the family definitions are carried through unchanged, the mapping is sorted by weakness id - so `--check` can compare the
committed file byte for byte.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "src"))

from tracex.core.limits import repo_root  # noqa: E402 - the path above has to come first
from tracex.deterministic.adjudicate.validation import (  # noqa: E402
    FAMILIES_FILE,
    WEAKNESSES_DIR,
    FamiliesUnavailable,
    declared_families,
)

#: The order the keys of the published document are written in, so a regeneration is a diff of values and not of shape.
KEYS = ("version", "note", "families", "weaknesses")


def document(root: Path | None = None) -> dict[str, Any]:
    """The families file the records imply, with the definitions and the note carried through unchanged."""
    base = root or repo_root()
    path = base / FAMILIES_FILE
    committed = json.loads(path.read_text(encoding="utf-8"))
    declared = declared_families(base)
    mapping: dict[str, str] = {}
    for record_path in sorted((base / WEAKNESSES_DIR).glob("*.json")):
        record = json.loads(record_path.read_text(encoding="utf-8"))
        weakness_id = record.get("id")
        family = record.get("family")
        if not isinstance(weakness_id, str):
            raise FamiliesUnavailable(f"{WEAKNESSES_DIR}/{record_path.name}: no id")
        if not isinstance(family, str) or family not in declared:
            raise FamiliesUnavailable(
                f"{weakness_id}: family {family!r} is not one of {', '.join(sorted(declared))}")
        mapping[weakness_id] = family
    out: dict[str, Any] = {
        "version": committed.get("version"),
        "note": committed.get("note"),
        "families": {name: committed["families"][name] for name in sorted(declared)},
        "weaknesses": dict(sorted(mapping.items())),
    }
    return {key: out[key] for key in KEYS if key in out}


def rendered(root: Path | None = None) -> str:
    return json.dumps(document(root), indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Keep catalog/families.json generated from the weakness records.")
    parser.add_argument("--check", action="store_true", help="fail when the committed file is out of date")
    args = parser.parse_args(argv)
    base = repo_root()
    path = base / FAMILIES_FILE
    wanted = rendered(base)
    current = path.read_text(encoding="utf-8")
    if wanted == current:
        count = len(document(base)["weaknesses"])
        print(f"{FAMILIES_FILE.as_posix()} matches the {count} weakness records")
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
