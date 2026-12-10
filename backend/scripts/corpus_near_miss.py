"""The near-miss corpus: every capability's near-miss tree, scanned, counted, and compared to a baseline.

A near miss is a tree that looks like the defect and is not one. The fixture suite already proves each near-miss tree is
quiet for its own capability, one case at a time; this measures the same trees in one run and reports the numbers, so a
change that starts reporting a defect nobody has shows up as a moved number rather than as nothing at all.

The rule this runner follows is the one the phase plan set for the measuring jobs: it is a report and never a gate. A
number being low is not a failure and never has been. The run fails only when a number differs from the committed
baseline, because that is a change nobody has looked at yet, and the fix is to read the diff and either explain it or
correct it and rewrite the baseline.

    cd backend
    python scripts/corpus_near_miss.py --write   # after reading the numbers
    python scripts/corpus_near_miss.py --check   # what CI runs
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.test_fixture_suite import _database, run_fixture  # noqa: E402  (the database the suite already uses)

from tracex.core.limits import repo_root  # noqa: E402
from tracex.deterministic.catalog import load_registry  # noqa: E402

BASELINE = "docs/records/corpus/near-miss-baseline.json"


@contextmanager
def admin_database():
    """An admin database URL: the one CI provides, or an embedded server the way the test suite starts one."""
    external = os.environ.get("TRACEX_TEST_DATABASE_URL")
    if external:
        yield external
        return
    import pgserver

    server = pgserver.get_server(Path(tempfile.mkdtemp(prefix="tracex-corpus-pg-")), cleanup_mode="delete")
    try:
        yield server.get_uri().replace("postgresql://", "postgresql+psycopg://", 1)
    finally:
        server.cleanup()


def near_miss_trees(repo: Path) -> list[tuple[str, str]]:
    """Every capability that ships a near-miss tree, as (capability id, path relative to the repository)."""
    out: list[tuple[str, str]] = []
    for check in sorted((repo / "catalog" / "checks").iterdir()):
        tree = check / "fixtures" / "near_miss"
        if tree.is_dir() and any(f.is_file() for f in tree.rglob("*")):
            out.append((check.name, tree.relative_to(repo).as_posix()))
    return out


def measure(admin_url: str, trees: list[tuple[str, str]], only: list[str] | None = None) -> dict[str, dict]:
    """Scan each tree once and count what came back: its own weakness, and anything else the run reported."""
    reg = load_registry()
    counts: dict[str, dict] = {}
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for cap_id, rel in trees:
            if only and not any(token in cap_id for token in only):
                continue
            with _database(admin_url) as url:
                state, payload = run_fixture(url, work, rel)
            cap = reg.capabilities[cap_id]
            findings = payload.get("findings", [])
            own = [f for f in findings if f["weakness_id"] == cap["weakness_id"]]
            counts[cap_id] = {
                "state": state,
                "own_weakness": len(own),
                "other_findings": sorted({f["weakness_id"] for f in findings if f["weakness_id"] != cap["weakness_id"]}),
            }
    return counts


def _load_baseline(repo: Path) -> dict[str, dict] | None:
    path = repo / BASELINE
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))["capabilities"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true", help="write the baseline from this run")
    group.add_argument("--check", action="store_true", help="fail when a number differs from the baseline")
    parser.add_argument("--only", nargs="*", help="measure only these capability ids (a substring match), for a quick look")
    args = parser.parse_args(argv)

    repo = repo_root()
    trees = near_miss_trees(repo)
    if not trees:
        print("no near-miss trees in the catalogue", file=sys.stderr)
        return 2

    with admin_database() as admin:
        counts = measure(admin, trees, args.only)
    total = sum(c["own_weakness"] for c in counts.values())
    if not counts:
        print("no near-miss trees matched the requested capabilities", file=sys.stderr)
        return 2
    incomplete = sorted(cap for cap, row in counts.items() if row["state"] != "completed")
    if incomplete:
        print("incomplete near-miss scans: " + ", ".join(incomplete), file=sys.stderr)
        return 2

    if args.write:
        # Only an explicitly selected subset may preserve the unmeasured rows. A full rebuild drops deleted trees.
        path = repo / BASELINE
        merged = dict(_load_baseline(repo) or {}) if args.only else {}
        merged.update(counts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"trees": len(merged),
                                    "own_weakness_total": sum(c["own_weakness"] for c in merged.values()),
                                    "capabilities": merged},
                                   indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"wrote {BASELINE}: {len(merged)} trees ({len(counts)} measured now), "
              f"{sum(c['own_weakness'] for c in merged.values())} finding(s) on a near miss")
        return 0

    baseline = _load_baseline(repo)
    if baseline is None:
        print(f"{BASELINE} is missing: run --write once and commit it", file=sys.stderr)
        return 2
    moved = [f"{cap_id}: still in the baseline but no longer has a near-miss tree"
             for cap_id in sorted(baseline.keys() - counts.keys())] if not args.only else []
    for cap_id, now in sorted(counts.items()):
        before = baseline.get(cap_id)
        if before is None:
            moved.append(f"{cap_id}: not in the baseline")
        elif before != now:
            moved.append(f"{cap_id}: was {before}, now {now}")
    print(f"near-miss corpus: {len(counts)} trees, {total} finding(s) on a near miss, baseline "
          f"{baseline and sum(c['own_weakness'] for c in baseline.values())}")
    if moved:
        print("a number moved:", file=sys.stderr)
        for line in moved:
            print("  " + line, file=sys.stderr)
        return 1
    print("every number matches the baseline")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
