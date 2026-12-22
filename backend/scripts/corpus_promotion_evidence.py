"""The promotion evidence: every capability with four fixture trees, scanned, and the numbers written down.

`test_catalog_promotion.py` refuses a support state above `implemented` unless the record names a scan record and the
tree carries a positive, a clean, a fixed and a near-miss fixture. This runner produces the machine-readable half of
that claim: one row per capability, one row per tree, with the tree digest, the snapshot digest, how many files the
check reviewed, how many findings its own rule produced, and how many of those reached `validated`.

It is a report and never a gate. A number being low is not a failure; the run fails only when a scan does not complete,
because a tree nobody finished scanning is not evidence.

    cd backend
    python scripts/corpus_promotion_evidence.py --write            # every capability with four trees
    python scripts/corpus_promotion_evidence.py --write --only CAP-WK-016   # a subset, merged into the file
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from corpus_near_miss import admin_database  # noqa: E402
from tests.test_fixture_suite import _database, run_fixture  # noqa: E402

from tracex.core.limits import repo_root  # noqa: E402
from tracex.deterministic.catalog import load_registry  # noqa: E402

EVIDENCE = "docs/records/corpus/phase5-promotion-evidence.json"
OWASP = "docs/records/corpus/owasp-python-baseline.json"
KINDS = ("positive", "clean", "fixed", "near_miss")


def tree_digest(folder: Path) -> str:
    """Content only, in file-name order: the same digest the promotion test computes for the same tree."""
    digest = hashlib.sha256()
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        digest.update(path.read_bytes())
    return digest.hexdigest()


def own_findings(db_url: str, cap: dict, payload: dict) -> list[dict]:
    """Findings for this capability's weakness that carry evidence from its own rule, not only the same weakness."""
    from sqlalchemy import create_engine, text

    engine = create_engine(db_url)
    try:
        with engine.connect() as connection:
            evidence_ids = {str(row[0]) for row in connection.execute(text(
                "SELECT id FROM evidence WHERE provenance->>'rule_id' = :rule AND source_kind = 'tool_observation'"
            ), {"rule": cap["rule_id"]})}
    finally:
        engine.dispose()
    return [f for f in payload.get("findings", [])
            if f["weakness_id"] == cap["weakness_id"]
            and any(item["id"] in evidence_ids for item in f.get("evidence", []))]


def reviewed_count(cap: dict, payload: dict) -> int:
    rows = [r for r in payload.get("coverage", {}).get("records", []) if r["check_id"] == cap["id"]]
    return max((r.get("reviewed_count") or 0) for r in rows) if rows else 0


def owasp_categories(reg, cap: dict, baseline: dict) -> dict:
    cwes = {cwe.removeprefix("CWE-") for cwe in reg.weaknesses[cap["weakness_id"]]["cwe"]}
    return {category: {"cases": row["cases"], "true_positive": row["true_positive"],
                       "false_positive": row["false_positive"]}
            for category, row in baseline.get("by_category", {}).items() if cwes.intersection(row["cwe"])}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="write the evidence file from this run")
    parser.add_argument("--only", nargs="*", help="measure only these capability ids (a substring match)")
    args = parser.parse_args(argv)

    repo = repo_root()
    reg = load_registry()
    owasp = json.loads((repo / OWASP).read_text(encoding="utf-8"))
    targets = []
    for cap in sorted(reg.capabilities.values(), key=lambda c: c["id"]):
        fixtures = cap.get("fixtures") or {}
        if not all(kind in fixtures for kind in KINDS):
            continue
        if args.only and not any(token in cap["id"] for token in args.only):
            continue
        targets.append(cap)
    if not targets:
        print("no capability carries all four fixture trees", file=sys.stderr)
        return 2

    records: dict[str, dict] = {}
    incomplete: list[str] = []
    with admin_database() as admin, tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for cap in targets:
            rows = {}
            for kind in KINDS:
                rel = cap["fixtures"][kind]
                with _database(admin) as url:
                    state, payload = run_fixture(url, work, rel)
                    own = own_findings(url, cap, payload)
                rows[kind] = {
                    "path": rel,
                    "state": state,
                    "tree_digest": tree_digest(repo / rel),
                    "snapshot_digest": payload.get("snapshot_digest"),
                    "reviewed_count": reviewed_count(cap, payload),
                    "own_rule_findings": len(own),
                    "own_rule_validated": sum(1 for f in own if f.get("validation_state") == "validated"),
                }
                if state != "completed":
                    incomplete.append(f"{cap['id']} ({kind})")
            records[cap["id"]] = {
                "fixtures": rows,
                "near_miss_own_findings": rows["near_miss"]["own_rule_findings"],
                "owasp_categories": owasp_categories(reg, cap, owasp),
            }
            print(f"{cap['id']}: positive {rows['positive']['own_rule_findings']} own / "
                  f"{rows['positive']['own_rule_validated']} validated, quiet "
                  f"{rows['clean']['own_rule_findings']}/{rows['fixed']['own_rule_findings']}/"
                  f"{rows['near_miss']['own_rule_findings']}", flush=True)
    if incomplete:
        print("incomplete scans: " + ", ".join(incomplete), file=sys.stderr)
        return 2
    if args.write:
        path = repo / EVIDENCE
        merged = dict(json.loads(path.read_text(encoding="utf-8"))) if args.only and path.is_file() else {}
        merged.update(records)
        path.write_text(json.dumps(merged, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"wrote {EVIDENCE}: {len(merged)} capabilities ({len(records)} measured now)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
