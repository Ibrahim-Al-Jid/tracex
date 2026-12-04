"""What the pinned advisory snapshot leaves out, measured against the whole OSV npm export (R1.2, "the incomplete advisory database").

`scripts/advisory_snapshot.py` keeps every GitHub-reviewed (GHSA-) npm advisory that is not withdrawn and leaves out malware reports
(MAL-), withdrawn records and anything newer than its export. This module measures those exclusions instead of describing them:

- `composition` counts the records of an export by id prefix, withdrawal and presence in the snapshot, and lists what is newer than the
  snapshot's `export_last_modified`.
- `corpus_effect` scans the Express corpus with a database that adds everything the snapshot omits (for the packages the corpus holds)
  and lists the matches the snapshot cannot make.

Network is used only to download the export, by a person; everything here reads a local export file.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

from tracex_eval import express_corpus as ec

REPO = Path(__file__).resolve().parents[2]
SNAPSHOT_DIR = REPO / "knowledge" / "advisories" / "osv-snapshot"
EXPORT_URL = "https://osv-vulnerabilities.storage.googleapis.com/npm/all.zip"


def composition(export_zip: Path, snapshot_meta: dict[str, Any]) -> dict[str, Any]:
    snap = set(snapshot_meta["records"])
    c: Counter[str] = Counter()
    newer: list[str] = []
    cutoff = snapshot_meta["latest_record_modified"]
    with zipfile.ZipFile(export_zip) as z:
        for name in z.namelist():
            doc = json.loads(z.read(name))
            prefix = doc["id"].split("-")[0]
            c["records"] += 1
            c[f"prefix_{prefix}"] += 1
            if doc.get("withdrawn"):
                c[f"withdrawn_{prefix}"] += 1
            elif doc["id"] in snap:
                c["in_snapshot"] += 1
            else:
                c[f"live_not_in_snapshot_{prefix}"] += 1
                if doc.get("modified", "") > cutoff:
                    newer.append(doc["id"])
    in_export = c["in_snapshot"]
    return {"export_records": c["records"], "by_prefix": {k[7:]: v for k, v in sorted(c.items()) if k.startswith("prefix_")},
            "withdrawn": {k[10:]: v for k, v in sorted(c.items()) if k.startswith("withdrawn_")},
            "live_records_not_in_snapshot": {k[21:]: v for k, v in sorted(c.items()) if k.startswith("live_not_in_snapshot_")},
            "snapshot_records": len(snap), "snapshot_records_found_in_export": in_export,
            "snapshot_records_missing_from_export": len(snap) - in_export,
            "modified_after_the_newest_snapshot_record": {"count": len(newer), "by_prefix": dict(Counter(i.split("-")[0] for i in newer))}}


def _db_for(export_zip: Path, names: set[str], dest: Path) -> None:
    """A database of every live record of the export that names one of `names` (a whole-export scan would only slow the run)."""
    target = dest / "osv-scalibr" / "npm"
    target.mkdir(parents=True)
    with zipfile.ZipFile(export_zip) as src, zipfile.ZipFile(target / "all.zip", "w", zipfile.ZIP_DEFLATED) as out:
        for name in src.namelist():
            doc = json.loads(src.read(name))
            if not doc.get("withdrawn") and any(a.get("package", {}).get("name") in names for a in doc.get("affected", [])):
                out.writestr(name, json.dumps(doc, sort_keys=True))


def _scan(binary: Path, db: Path, tree: Path) -> list[dict[str, Any]]:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "o.json"
        argv = [str(binary), "scan", "source", "--offline", "--no-ignore", "--format", "json", "--all-packages", "--output-file", str(out),
                "--verbosity", "error", "-r", str(tree)]
        subprocess.run(argv, capture_output=True, text=True, timeout=600, check=False,
                       env={**os.environ, "OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY": str(db)})
        doc = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {"results": []}
    rows = []
    for r in doc["results"]:
        for p in r.get("packages", []):
            if p["package"].get("ecosystem") == "npm":
                rows.append({"lockfile": Path(r["source"]["path"]).relative_to(tree).as_posix(), "name": p["package"]["name"],
                             "version": p["package"].get("version", ""), "ids": sorted(v["id"] for v in p.get("vulnerabilities", []))})
    return rows


def corpus_effect(export_zip: Path, binary: Path, trees: dict[str, Path], snapshot_meta: dict[str, Any]) -> dict[str, Any]:
    snap = set(snapshot_meta["records"])
    names: set[str] = set()
    with tempfile.TemporaryDirectory() as tmp:
        for tree in trees.values():  # names of every npm package the corpus holds, read with an empty database
            empty = Path(tmp) / "empty"
            (empty / "osv-scalibr" / "npm").mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(empty / "osv-scalibr" / "npm" / "all.zip", "w"):
                pass
            names |= {r["name"] for r in _scan(binary, empty, tree)}
        db = Path(tmp) / "full"
        _db_for(export_zip, names, db)
        extra: list[dict[str, Any]] = []
        triples = 0
        for case, tree in sorted(trees.items()):
            for r in _scan(binary, db, tree):
                for i in r["ids"]:
                    triples += 1
                    if i not in snap:
                        extra.append({"case": case, "lockfile": r["lockfile"], "package": r["name"], "version": r["version"], "advisory": i})
    return {"corpus_packages": len(names), "matches_with_full_db": triples, "matches_only_the_full_db_makes": len(extra),
            "extra_matches_by_prefix": dict(Counter(e["advisory"].split("-")[0] for e in extra)),
            "distinct_extra_triples": len({(e["package"], e["version"], e["advisory"]) for e in extra}),
            "extra_matches": extra}


if __name__ == "__main__":
    if sys.argv[1:2] == ["run"] and len(sys.argv) >= 6:
        meta = json.loads((SNAPSHOT_DIR / "SNAPSHOT.json").read_text(encoding="utf-8"))
        export, binary, report, sources = (Path(a) for a in sys.argv[2:6])
        trees = {c["id"]: sources / c["id"] for c in ec.load_cases() if (sources / c["id"]).exists()}
        rep = {"dataset": "express-config-corpus@1", "export": EXPORT_URL,
               "snapshot_export_last_modified": meta["export_last_modified"], "composition": composition(export, meta),
               "corpus_effect": corpus_effect(export, binary, trees, meta)}
        report.write_text(json.dumps(rep, indent=1) + "\n")
        print(json.dumps({"composition": rep["composition"], "corpus_effect": {k: v for k, v in rep["corpus_effect"].items() if k != "extra_matches"}}, indent=1))
    else:
        sys.exit("usage: python -m tracex_eval.advisory_gap run <export all.zip> <osv-scanner> <report.json> <sources-dir>")
