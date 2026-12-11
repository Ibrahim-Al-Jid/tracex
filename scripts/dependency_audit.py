"""The dependency audit gate: every advisory our own dependency trees carry is either fixed or recorded with a reason.

The product's dependencies are part of its attack surface, and until this existed nothing in the pipeline looked at them:
the pinned tool versions were installed and the images were built, and a known-vulnerable release of anything we ship
would have merged green.

Two auditors, one verdict. ``pip-audit`` reads the Python environment the lock installs and ``npm audit`` reads
``frontend/package-lock.json``; their JSON is what this script reads, so the decision it makes is testable without the
network. The rule is: an advisory that is not in ``configs/dependency-audit.json`` fails, a recorded advisory whose fix
is available also fails (bump it instead of recording it), and a recorded advisory that the auditors no longer report
fails too, so the record cannot outlive the reason for it. A record entry without a reason fails.

    python scripts/dependency_audit.py --pip-json pip-audit.json --npm-json npm-audit.json

Exit 0 when everything an advisory covers is accounted for, 1 otherwise.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RECORD = ROOT / "configs" / "dependency-audit.json"

#: A GHSA id, which is what npm puts in the url of an advisory it reports.
_GHSA = re.compile(r"(GHSA-[0-9a-z]{4}-[0-9a-z]{4}-[0-9a-z]{4})")


def python_advisories(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """One row per advisory ``pip-audit --format json`` reports, with whether a fix exists."""
    rows = []
    for dependency in payload.get("dependencies") or []:
        for vuln in dependency.get("vulns") or []:
            rows.append({"ecosystem": "pypi", "id": str(vuln.get("id")), "package": dependency.get("name"),
                         "version": dependency.get("version"), "fix_available": bool(vuln.get("fix_versions"))})
    return rows


def _npm_id(via: dict[str, Any]) -> str:
    found = _GHSA.search(str(via.get("url") or ""))
    return found.group(1) if found else f"npm-{via.get('source')}"


def npm_advisories(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """One row per advisory ``npm audit --json`` reports.

    A ``via`` entry that is a string names the dependency that carries the advisory, not the advisory itself, so only the
    object entries are advisories. One advisory reaches several packages; it is one row, because it is one decision.
    """
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    for package, vuln in (payload.get("vulnerabilities") or {}).items():
        for via in vuln.get("via") or []:
            if not isinstance(via, dict):
                continue
            advisory = _npm_id(via)
            fix = vuln.get("fixAvailable")
            rows[(("npm"), advisory)] = {"ecosystem": "npm", "id": advisory, "package": package, "version": None,
                                         "fix_available": isinstance(fix, dict) or fix is True}
    return list(rows.values())


def recorded(path: Path = RECORD) -> dict[str, dict[str, Any]]:
    entries = json.loads(path.read_text(encoding="utf-8")).get("recorded") or []
    return {f"{entry.get('ecosystem')}:{entry.get('id')}": entry for entry in entries}


def problems(python_payload: dict[str, Any], npm_payload: dict[str, Any],
             record: dict[str, dict[str, Any]]) -> list[str]:
    """Everything that makes the audit a failure, in the words the job prints."""
    reported = {f"{row['ecosystem']}:{row['id']}": row
                for row in python_advisories(python_payload) + npm_advisories(npm_payload)}
    found: list[str] = []
    for key, row in sorted(reported.items()):
        entry = record.get(key)
        if entry is None:
            fixed = "a fix is available" if row["fix_available"] else "no fix is available, so record it with a reason"
            found.append(f"{row['ecosystem']} {row['id']} in {row['package']} {row['version'] or ''}".rstrip()
                         + f": not recorded ({fixed})")
            continue
        if not str(entry.get("reason") or "").strip():
            found.append(f"{key}: recorded without a reason")
        if row["fix_available"]:
            found.append(f"{key}: a fix is available, so upgrade instead of recording it")
    for key, entry in sorted(record.items()):
        if key not in reported:
            found.append(f"{key}: recorded but no longer reported, so the record is stale ({entry.get('package')})")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fail on a dependency advisory that is not accounted for.")
    parser.add_argument("--pip-json", type=Path, required=True, help="pip-audit --format json output")
    parser.add_argument("--npm-json", type=Path, required=True, help="npm audit --json output")
    parser.add_argument("--record", type=Path, default=RECORD, help="the advisories recorded with a reason")
    args = parser.parse_args(argv)
    python_payload = json.loads(args.pip_json.read_text(encoding="utf-8"))
    npm_payload = json.loads(args.npm_json.read_text(encoding="utf-8"))
    found = problems(python_payload, npm_payload, recorded(args.record))
    if found:
        for line in found:
            print(f"::error title=dependency-audit::{line}")
        return 1
    print("every reported advisory is fixed or recorded with a reason")
    return 0


if __name__ == "__main__":
    sys.exit(main())
