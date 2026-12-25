"""Print how old each pinned advisory export is. Informational: it reads, it prints, and it exits 0.

Each `catalog/advisories/osv-snapshot/SNAPSHOT*.json` records `export_last_modified`, the HTTP `Last-Modified` of the
OSV export it was built from. That date is the pin's own statement of when the data was taken, and it is what
`docs/tree-facts.md` prints. This script turns it into an age against a date you pass in, so a run summary can show how
far the pin has drifted from the weekly cadence the refresh workflow runs on.

    python scripts/advisory_age.py --as-of 2026-12-25 [--summary FILE]

It never fails a job, blocks a merge, refreshes anything or touches the data: the age is a fact to look at, and the
threshold below is a proposal for review rather than policy. Nothing here dispatches a workflow or needs a permission.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import NamedTuple

SNAPSHOT_DIR = Path(__file__).resolve().parents[1] / "catalog" / "advisories" / "osv-snapshot"

#: How old an export may be before it is worth a look. A proposal for review, not policy: the refresh workflow runs
#: weekly (Mondays 03:35 UTC), so a month is four missed runs and not a routine gap.
PROPOSED_MAX_AGE_DAYS = 30


class Unreadable(NamedTuple):
    """A snapshot this script could not read, with the reason, so the table can say so instead of failing."""

    name: str
    reason: str


def ages(as_of: dt.date) -> tuple[list[tuple[str, str, str, int]], list[Unreadable]]:
    """(file, ecosystem, export date as recorded, age in days) for every export this script could read, and the ones it
    could not, with the reason. Nothing here raises: a malformed snapshot becomes a row in the second list, so the step
    that prints this table cannot fail a job on a file it was only asked to describe."""
    rows: list[tuple[str, str, str, int]] = []
    unreadable: list[Unreadable] = []
    for path in sorted(SNAPSHOT_DIR.glob("SNAPSHOT*.json")):
        try:
            data = json.loads(path.read_text())
            if not isinstance(data, dict):
                raise TypeError(f"the file holds a {type(data).__name__}, not an object with export_last_modified")
            recorded = data.get("export_last_modified", "")
            if not recorded:
                raise ValueError("no export_last_modified")
            taken = parsedate_to_datetime(recorded).date()
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            unreadable.append(Unreadable(path.name, f"{type(exc).__name__}: {exc}"))
            continue
        rows.append((path.name, data.get("ecosystem", "?"), recorded, (as_of - taken).days))
    return rows, unreadable


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", required=True, help="the date to measure against, as YYYY-MM-DD")
    parser.add_argument("--summary", default="", help="append the table to this file, for a run summary")
    args = parser.parse_args(argv)
    as_of = dt.date.fromisoformat(args.as_of)

    rows, unreadable = ages(as_of)
    lines = ["### Advisory snapshot age", "",
             f"Measured on {as_of.isoformat()}. The threshold below is a proposal for review, not policy.", "",
             "| Export | Ecosystem | Export last modified | Age (days) |", "|---|---|---|---|"]
    lines += [f"| `{name}` | `{eco}` | {recorded} | {age} |" for name, eco, recorded, age in rows]
    if unreadable:
        lines += ["", "Unreadable, and left out of the count above:", "", "| Export | Reason |", "|---|---|"]
        lines += [f"| `{row.name}` | {row.reason} |" for row in unreadable]
    stale = [row for row in rows if row[3] > PROPOSED_MAX_AGE_DAYS]
    lines += ["",
              f"Proposed threshold: {PROPOSED_MAX_AGE_DAYS} days, against a weekly refresh cadence. "
              f"{len(stale)} of {len(rows)} export(s) are older than it."]
    if stale:
        lines.append("A refresh is outstanding: the procedure is in `docs/foundation/dependency-scan.md`.")
    text = "\n".join(lines)
    print(text)
    if args.summary:
        with open(args.summary, "a", encoding="utf-8") as handle:
            handle.write(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
