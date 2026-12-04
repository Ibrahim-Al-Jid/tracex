"""Precision of the offline dependency matches on real lockfiles (datasets/express-config-corpus).

`run` scans every pinned source tree of the Express corpus with the pinned OSV-Scanner exactly as `tool-definitions/osv-scanner.json`
does (offline, the committed advisory snapshot, `--all-packages`) and then asks two independent questions of each match, a
(package, version, advisory) triple:

1. Does OSV-Scanner's answer follow the advisory's own affected ranges? `semver_match.affected_by` re-derives every match from the
   snapshot records without OSV-Scanner, in both directions (a match it did not make, and a range hit it did not report).
2. Does an unrelated engine agree? The npm registry's bulk advisory service (the one behind `npm audit`) is asked about every
   distinct (package, version) found, once, by `fetch-reference` (network). `run` reads that stored answer and applies its ranges.

Every disagreement is classified, never dropped. Neither check can show that an advisory is right or that the code calls the
vulnerable function: this measures whether the match is the match the advisory data and a second engine describe.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from tracex_eval import express_corpus as ec
from tracex_eval import semver_match as sm

REPO = Path(__file__).resolve().parents[2]
SNAPSHOT_DIR = REPO / "knowledge" / "advisories" / "osv-snapshot"
REFERENCE = ec.ROOT / "dependency-reference-npm-bulk.json"
BULK_URL = "https://registry.npmjs.org/-/npm/v1/security/advisories/bulk"
OSV_OK = (0, 1)  # the tool definition's ok_exit_codes
EXIT_NO_SOURCES = 128
EXIT_EXTRACTION = 127
Triple = tuple[str, str, str]


def load_index(snapshot_dir: Path = SNAPSHOT_DIR) -> dict[str, list[tuple[str, dict[str, Any]]]]:
    """package name -> [(advisory id, affected entry)] for the npm records of the snapshot."""
    index: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    with zipfile.ZipFile(snapshot_dir / "osv-scalibr" / "npm" / "all.zip") as z:
        for name in z.namelist():
            doc = json.loads(z.read(name))
            for entry in doc.get("affected", []):
                if entry.get("package", {}).get("ecosystem") == "npm":
                    index[entry["package"]["name"]].append((doc["id"], entry))
    return index


def run_osv(binary: Path, tree: Path, snapshot_dir: Path = SNAPSHOT_DIR, no_ignore: bool = False) -> tuple[int, dict[str, Any] | None]:
    """One tree, the tool definition's argv. Returns (exit code, parsed JSON or None when no output was written)."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "osv.json"
        argv = [str(binary), "scan", "source", "--offline", "--format", "json", "--all-packages", "--output-file", str(out),
                "--verbosity", "error"]
        if no_ignore:
            argv.append("--no-ignore")
        env = {**os.environ, "OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY": str(snapshot_dir)}
        p = subprocess.run([*argv, "-r", str(tree)], capture_output=True, text=True, timeout=600, check=False, env=env)
        doc = json.loads(out.read_text(encoding="utf-8")) if out.exists() else None
        return p.returncode, doc


def packages_of(doc: dict[str, Any] | None, tree: Path) -> list[dict[str, Any]]:
    """npm packages of one OSV-Scanner document: lockfile (relative), name, version, dependency groups, matched advisory ids."""
    out: list[dict[str, Any]] = []
    for r in (doc or {}).get("results", []):
        lock = Path(r["source"]["path"]).relative_to(tree).as_posix()
        for p in r.get("packages", []):
            pk = p["package"]
            if pk.get("ecosystem") != "npm":
                continue
            out.append({"lockfile": lock, "name": pk["name"], "version": pk.get("version", ""),
                        "groups": sorted(p.get("dependency_groups", [])), "ids": sorted(v["id"] for v in p.get("vulnerabilities", []))})
    return out


def own_matches(packages: list[dict[str, Any]], index: dict[str, list[tuple[str, dict[str, Any]]]]) -> tuple[set[Triple], int]:
    """Triples the snapshot's own ranges give, and how many versions were not semver (never matched, never guessed)."""
    hits: set[Triple] = set()
    unparsed = 0
    for p in packages:
        if sm.parse(p["version"]) is None:
            unparsed += 1
            continue
        for adv_id, entry in index.get(p["name"], ()):
            if sm.affected_by(p["version"], entry):
                hits.add((p["name"], p["version"], adv_id))
    return hits, unparsed


def reference_matches(pairs: set[tuple[str, str]], reference: dict[str, Any]) -> set[Triple]:
    hits: set[Triple] = set()
    for name, version in pairs:
        for adv in reference["advisories"].get(name, ()):
            if sm.npm_range_satisfies(version, adv["vulnerable_versions"]):
                hits.add((name, version, adv["id"]))
    return hits


def fetch_reference(pairs: set[tuple[str, str]], batch: int = 300) -> dict[str, Any]:
    """NETWORK. One bulk query per `batch` packages. Keeps only the advisory id and the vulnerable range."""
    by_name: dict[str, set[str]] = defaultdict(set)
    for name, version in pairs:
        by_name[name].add(version)
    names = sorted(by_name)
    advisories: dict[str, list[dict[str, str]]] = {}
    for i in range(0, len(names), batch):
        body = json.dumps({n: sorted(by_name[n]) for n in names[i:i + batch]}).encode()
        req = urllib.request.Request(BULK_URL, data=body, headers={"content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as r:
            answer = json.loads(r.read())
        for name, advs in answer.items():
            advisories[name] = sorted(({"id": a["url"].rsplit("/", 1)[-1], "vulnerable_versions": a["vulnerable_versions"]} for a in advs),
                                      key=lambda a: a["id"])
    return {"version": 1, "source": BULK_URL, "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "queried_packages": len(names), "queried_pairs": len(pairs), "advisories": dict(sorted(advisories.items()))}


def classify_disagreements(osv_only: set[Triple], ref_only: set[Triple], snapshot_ids: set[str]) -> dict[str, list[Any]]:
    """Name a reason for each triple one side has and the other lacks."""
    out: dict[str, list[Any]] = {"osv_only_prerelease_reference_ignores": [], "osv_only_unexplained": [],
                                 "reference_only_not_in_snapshot": [], "reference_only_unexplained": []}
    for t in sorted(osv_only):
        out["osv_only_prerelease_reference_ignores" if sm.has_prerelease(t[1]) else "osv_only_unexplained"].append(list(t))
    for t in sorted(ref_only):
        out["reference_only_not_in_snapshot" if t[2] not in snapshot_ids else "reference_only_unexplained"].append(list(t))
    return out


def _rate(k: int, n: int) -> dict[str, Any]:
    return ec._rate(k, n)


def measure(trees: dict[str, Path], binary: Path, reference: dict[str, Any]) -> dict[str, Any]:
    index = load_index()
    snap = json.loads((SNAPSHOT_DIR / "SNAPSHOT.json").read_text(encoding="utf-8"))
    ids = set(snap["records"])
    exits: Counter[str] = Counter()
    cases: dict[str, Any] = {}
    all_pkgs: list[dict[str, Any]] = []
    recovered: list[dict[str, Any]] = []
    for case, tree in sorted(trees.items()):
        code, doc = run_osv(binary, tree)
        exits[str(code)] += 1
        pk = packages_of(doc, tree)
        all_pkgs += [{**p, "case": case} for p in pk]
        entry: dict[str, Any] = {"exit": code, "lockfiles": len({p["lockfile"] for p in pk}), "packages": len(pk),
                                 "matched_package_versions": sum(1 for p in pk if p["ids"])}
        if code == EXIT_NO_SOURCES:
            code2, doc2 = run_osv(binary, tree, no_ignore=True)
            pk2 = packages_of(doc2, tree)
            if pk2:  # a lockfile exists but the tree's own .gitignore hid it from the tool
                entry["hidden_by_gitignore"] = {"exit_without_ignore": code2, "lockfiles": sorted({p["lockfile"] for p in pk2})}
                recovered += [{**p, "case": case} for p in pk2]
        elif code in OSV_OK:
            code2, doc2 = run_osv(binary, tree, no_ignore=True)
            have = {p["lockfile"] for p in pk}
            extra = [p for p in packages_of(doc2, tree) if p["lockfile"] not in have]
            if extra:
                entry["hidden_by_gitignore"] = {"exit_without_ignore": code2, "lockfiles": sorted({p["lockfile"] for p in extra})}
                recovered += [{**p, "case": case} for p in extra]
        cases[case] = entry
    osv_rows = {(p["case"], p["lockfile"], p["name"], p["version"], i) for p in all_pkgs for i in p["ids"]}
    osv_triples = {(n, v, i) for _, _, n, v, i in osv_rows}
    pairs = {(p["name"], p["version"]) for p in all_pkgs if p["version"]}
    mine, unparsed = own_matches(all_pkgs, index)
    ref = reference_matches(pairs, reference)
    classes = classify_disagreements(osv_triples - ref, ref - osv_triples, ids)
    group_rows = Counter()
    for p in all_pkgs:
        if p["ids"]:
            g = "runtime" if not p["groups"] else "+".join(p["groups"])
            group_rows[g] += len(p["ids"])
    rec_pairs = {(p["name"], p["version"]) for p in recovered}
    rec_mine, _ = own_matches(recovered, index)
    return {
        "dataset": "express-config-corpus@1",
        "osv_scanner": "2.7.1 offline, tool-definitions/osv-scanner.json argv",
        "snapshot": {"records": snap["record_count"], "packages": snap["package_count"], "export_last_modified": snap["export_last_modified"]},
        "reference": {"source": reference["source"], "fetched_at": reference["fetched_at"], "queried_pairs": reference["queried_pairs"]},
        "cases_total": len(trees), "exit_codes": dict(sorted(exits.items())),
        "cases_with_lockfile_output": sum(1 for c in cases.values() if c["lockfiles"]),
        "lockfiles": sum(c["lockfiles"] for c in cases.values()), "npm_packages": len(all_pkgs),
        "distinct_package_versions": len(pairs), "versions_not_semver": unparsed,
        "matches": {"rows": len(osv_rows), "distinct_triples": len(osv_triples),
                    "package_versions_with_a_match": sum(1 for p in all_pkgs if p["ids"]),
                    "rows_by_dependency_group": dict(sorted(group_rows.items()))},
        "own_ranges": {"agree": len(osv_triples & mine), "osv_only": sorted(map(list, osv_triples - mine)),
                       "own_only": sorted(map(list, mine - osv_triples))},
        "npm_reference": {"reference_triples": len(ref), "agree": len(osv_triples & ref),
                          "precision_vs_reference": _rate(len(osv_triples & ref), len(osv_triples)),
                          "recall_vs_reference": _rate(len(osv_triples & ref), len(ref)), **classes},
        "hidden_by_gitignore": {"cases": sorted(c for c, v in cases.items() if "hidden_by_gitignore" in v),
                                "extra_package_versions": len(rec_pairs), "extra_distinct_triples": len(rec_mine - osv_triples)},
        "cases": cases,
    }


def inventory_pairs(trees: dict[str, Path], binary: Path) -> set[tuple[str, str]]:
    out: set[tuple[str, str]] = set()
    for tree in trees.values():
        _, doc = run_osv(binary, tree, no_ignore=True)
        out |= {(p["name"], p["version"]) for p in packages_of(doc, tree) if p["version"]}
    return out


def _trees(root: Path | None) -> dict[str, Path]:
    base = root or ec.SOURCES
    return {c["id"]: base / c["id"] for c in ec.load_cases() if (base / c["id"]).exists()}


if __name__ == "__main__":
    cmd = sys.argv[1:2]
    if cmd == ["fetch-reference"] and len(sys.argv) >= 4:
        REFERENCE.write_text(json.dumps(fetch_reference(inventory_pairs(_trees(Path(sys.argv[3])), Path(sys.argv[2]))), indent=1) + "\n")
    elif cmd == ["run"] and len(sys.argv) >= 5:
        # the tree must sit outside any git work tree: OSV-Scanner honours .gitignore files above it as well as inside it
        rep = measure(_trees(Path(sys.argv[4])), Path(sys.argv[2]), json.loads(REFERENCE.read_text(encoding="utf-8")))
        Path(sys.argv[3]).write_text(json.dumps(rep, indent=1) + "\n")
        print(json.dumps({k: v for k, v in rep.items() if k != "cases"}, indent=1)[:4000])
    else:
        sys.exit("usage: python -m tracex_eval.dependency_corpus fetch-reference <osv-scanner> <sources-dir> | run <osv-scanner> <report.json> <sources-dir>")
