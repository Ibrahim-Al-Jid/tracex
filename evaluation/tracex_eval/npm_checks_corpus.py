"""Precision of the internal npm checks (TOOL-003) on the Express corpus (datasets/express-config-corpus).

The corpus is 88 public Express repositories at pinned commits (see its PROVENANCE.md). `run` executes the checks that ship in
`analyzer-runtime/checks/internal_checks.py` over each source tree, exactly as the analysis sandbox does (standard library
only, `internal_checks.py <src> <dest>`), and scores every finding against `npm-check-labels.json`:

- a finding is correct when the condition its check names is true at the reported location;
- its locator is exact when the reported line holds that condition;
- a finding with no label is an error, so a change to a check cannot add findings nobody has judged;
- `ic.npm.insecure-lockfile-source` reports one finding per line, so its labels are per lockfile with a finding count.

Precision is correct findings over all findings, with a Wilson 95 percent interval. Recall is not estimated here: it is only
what `missed` records after a separate search, and a check with no true instance on the corpus is reported as not measurable.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

from tracex_eval import express_corpus as ec

ROOT = ec.ROOT
LABELS = ROOT / "npm-check-labels.json"
CHECKS = Path(__file__).resolve().parents[2] / "analyzer-runtime" / "checks" / "internal_checks.py"
CHECK_IDS = (
    "ic.npm.lifecycle-script",
    "ic.npm.unpinned-dependency-range",
    "ic.npm.non-registry-dependency",
    "ic.npm.insecure-lockfile-source",
    "ic.npm.insecure-npmrc",
)
FILE_LEVEL = "ic.npm.insecure-lockfile-source"


class LabelError(ValueError):
    pass


def validate(doc: Any) -> dict[str, Any]:
    """Check the committed judgements before anything is scored, so a bad entry names itself."""
    if not isinstance(doc, dict) or doc.get("version") != 1:
        raise LabelError("npm-check-labels.json must be an object with version 1")
    seen: set[tuple[Any, ...]] = set()
    for e in doc.get("findings", []):
        key = (e.get("case"), e.get("check_id"), e.get("path"), e.get("line"))
        if e.get("check_id") not in CHECK_IDS or e.get("check_id") == FILE_LEVEL:
            raise LabelError(f"bad check id in {e!r}")
        if not isinstance(e.get("line"), int) or e["line"] < 1 or not isinstance(e.get("correct"), bool):
            raise LabelError(f"bad finding label {e!r}")
        if e.get("locator") not in ("exact", "wrong"):
            raise LabelError(f"locator must be exact or wrong in {e!r}")
        if key in seen:
            raise LabelError(f"finding labelled twice {e!r}")
        seen.add(key)
    for e in doc.get("lockfile_files", []):
        key = (e.get("case"), e.get("check_id"), e.get("path"))
        if e.get("check_id") != FILE_LEVEL or not isinstance(e.get("findings"), int) or e["findings"] < 1:
            raise LabelError(f"bad lockfile label {e!r}")
        if key in seen:
            raise LabelError(f"lockfile labelled twice {e!r}")
        seen.add(key)
    return doc


def load_labels() -> dict[str, Any]:
    return validate(json.loads(LABELS.read_text(encoding="utf-8")))


def run_checks(src: Path) -> dict[str, Any]:
    """Run the shipped checks over one tree the way the sandbox does and return their output."""
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "out.json"
        p = subprocess.run([sys.executable, str(CHECKS), str(src), str(dest)], capture_output=True, text=True, timeout=120, check=False)
        if p.returncode != 0:
            raise RuntimeError(f"internal checks exited {p.returncode}: {p.stderr[-200:]}")
        out: dict[str, Any] = json.loads(dest.read_text(encoding="utf-8"))
        return out


def _rate(k: int, n: int) -> dict[str, Any]:
    return ec._rate(k, n)


def score(findings: dict[str, list[dict[str, Any]]], labels: dict[str, Any]) -> dict[str, Any]:
    """`findings` maps a case id to the `results` list of the checks. Returns per-check counts and every finding to look at."""
    judged = {(e["case"], e["check_id"], e["path"], e["line"]): e for e in labels["findings"]}
    files = {(e["case"], e["check_id"], e["path"]): e for e in labels["lockfile_files"]}
    counts: dict[str, dict[str, int]] = {c: defaultdict(int) for c in CHECK_IDS}  # type: ignore[misc]
    problems: dict[str, list[Any]] = {"unlabelled": [], "incorrect": [], "wrong_locator": [], "stale_label": [], "count_differs": []}
    per_file: dict[tuple[str, str, str], int] = defaultdict(int)
    used: set[tuple[Any, ...]] = set()
    for case, results in findings.items():
        for r in results:
            cid = r["check_id"]
            c = counts[cid]
            c["findings"] += 1
            if cid == FILE_LEVEL:
                per_file[(case, cid, r["path"])] += 1
                continue
            key = (case, cid, r["path"], r["start"])
            lab = judged.get(key)
            if lab is None:
                problems["unlabelled"].append({"case": case, "check_id": cid, "path": r["path"], "line": r["start"]})
                continue
            used.add(key)
            c["correct"] += lab["correct"]
            c["exact_locator"] += lab["locator"] == "exact"
            if not lab["correct"]:
                problems["incorrect"].append({"case": case, "check_id": cid, "path": r["path"], "line": r["start"]})
            if lab["locator"] == "wrong":
                problems["wrong_locator"].append({"case": case, "check_id": cid, "path": r["path"], "line": r["start"],
                                                  "actual_line": lab.get("actual_line")})
    for fk, n in per_file.items():
        lab = files.get(fk)
        c = counts[FILE_LEVEL]
        if lab is None:
            problems["unlabelled"].append({"case": fk[0], "check_id": fk[1], "path": fk[2], "findings": n})
            continue
        used.add(fk)
        if lab["findings"] != n:
            problems["count_differs"].append({"case": fk[0], "path": fk[2], "labelled": lab["findings"], "found": n})
        c["correct"] += n if lab["correct"] else 0
        c["exact_locator"] += n
        if not lab["correct"]:
            problems["incorrect"].append({"case": fk[0], "check_id": fk[1], "path": fk[2], "findings": n})
        c["files"] += 1
        c["files_correct"] += bool(lab["correct"])
    for key in list(judged) + list(files):
        if key not in used:
            problems["stale_label"].append(list(key))
    by_check = {}
    for cid in CHECK_IDS:
        c = counts[cid]
        n = c["findings"]
        by_check[cid] = {"findings": n, "correct": c["correct"], "precision": _rate(c["correct"], n),
                         "exact_locator": _rate(c["exact_locator"], n)}
        if cid == FILE_LEVEL:
            # one lockfile of 2,000 lines is one repository's habit, so the per-lockfile rate is the honest sample size
            by_check[cid]["lockfiles"] = _rate(c["files_correct"], c["files"])
        if n == 0:
            by_check[cid]["note"] = labels.get("no_positive", {}).get(cid, "no finding on this corpus")
    return {"by_check": by_check, "problems": problems, "missed": labels.get("missed", [])}


def run(sources: Path | None = None) -> dict[str, Any]:
    labels = load_labels()
    root = sources or ec.SOURCES
    found: dict[str, list[dict[str, Any]]] = {}
    scanned = parse_errors = 0
    missing = []
    for c in ec.load_cases():
        d = root / c["id"]
        if not d.exists():
            missing.append(c["id"])
            continue
        out = run_checks(d)
        found[c["id"]] = out["results"]
        scanned += len(out["scanned"])
        parse_errors += len(out["parse_errors"])
    rep = score(found, labels)
    return {"dataset": "express-config-corpus@1", "checks": "analyzer-runtime/checks/internal_checks.py",
            "cases_total": len(found) + len(missing), "cases_scanned": len(found), "cases_sources_missing": missing,
            "files_scanned": scanned, "files_unparsed": parse_errors, **rep}


if __name__ == "__main__":
    if sys.argv[1:2] == ["run"]:
        report = run(Path(sys.argv[3]) if len(sys.argv) > 3 else None)
        Path(sys.argv[2] if len(sys.argv) > 2 else "npm-checks-report.json").write_text(json.dumps(report, indent=1) + "\n")
        print(json.dumps({k: v for k, v in report.items() if k != "problems"}, indent=1))
        sys.exit(1 if any(report["problems"].values()) and report["problems"]["unlabelled"] else 0)
    sys.exit("usage: python -m tracex_eval.npm_checks_corpus run [report.json] [sources-dir]")
