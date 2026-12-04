"""Express configuration corpus (datasets/express-config-corpus): detection quality of the `configuration` rule pack on real code.

The OpenSSF CVE Benchmark labels no case for the weaknesses the rules claim (CWE-614, CWE-1004, CWE-215, CWE-942), so it cannot
measure them (ADR-020, roadmap R1.2 "Not done"). This corpus does. It is a set of public Express repositories at pinned
commits (permissive licences; sources are downloaded by `fetch`, never vendored) with every instance of the four weaknesses
labelled by hand in `cases.json`. The harness runs the rules offline and scores each rule per labelled instance:

- true positive: a finding of that rule in the labelled file whose span, widened by LINE_WINDOW lines, holds the labelled line;
- false negative: a labelled instance with no such finding;
- false positive: a finding that matches no labelled instance of its rule. A finding on a line recorded as `ambiguous` is
  reported apart and is neither a hit nor a false positive.

Every repository is also a negative sample: code that looks similar (a conditional errorhandler, an env-driven `secure`, a
nodemailer `secure: false`) and is not a weakness must produce no finding. Ratios with no denominator are None, never 0 or 1.
The 95 percent interval is Wilson's; with this few labels it is wide and is reported next to every rate on purpose.
"""

from __future__ import annotations

import json
import math
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from tracex_eval import ossf

ROOT = Path(__file__).resolve().parents[1] / "datasets" / "express-config-corpus"
CASES = ROOT / "cases.json"
SOURCES = ROOT / "sources"
DIGESTS = ROOT / "sources.digests.json"
LINE_WINDOW = ossf.LINE_WINDOW
WEAKNESSES = ("WK-001", "WK-014", "WK-015", "WK-016")
PERMISSIVE = {"MIT", "Apache-2.0", "ISC", "BSD", "BSD-2-Clause", "BSD-3-Clause"}
_SHA = re.compile(r"[0-9a-f]{40}")
_REPO = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+\.git")


class CorpusError(ValueError):
    pass


def validate(doc: Any) -> list[dict[str, Any]]:
    """Check the committed labels before anything scans, so a bad entry names itself."""
    if not isinstance(doc, dict) or doc.get("version") != 1 or not isinstance(doc.get("cases"), list):
        raise CorpusError("cases.json must be an object with version 1 and a cases list")
    seen: set[str] = set()
    for c in doc["cases"]:
        cid = c.get("id") if isinstance(c, dict) else None
        if not isinstance(cid, str) or not cid or cid in seen:
            raise CorpusError(f"case id missing or repeated: {cid!r}")
        seen.add(cid)
        if not _REPO.fullmatch(str(c.get("repository", ""))):
            raise CorpusError(f"{cid}: repository must be a https://github.com/<owner>/<repo>.git URL")
        if not _SHA.fullmatch(str(c.get("commit", ""))):
            raise CorpusError(f"{cid}: commit must be a full 40 character lowercase sha")
        if c.get("license") not in PERMISSIVE:
            raise CorpusError(f"{cid}: licence must be one of {sorted(PERMISSIVE)}")
        keys: set[tuple[str, str, int]] = set()
        for lab in c.get("labels", []):
            k = (lab.get("weakness_id"), lab.get("file"), lab.get("line"))
            if k[0] not in WEAKNESSES or not isinstance(k[1], str) or not k[1] or not isinstance(k[2], int) or k[2] < 1:
                raise CorpusError(f"{cid}: bad label {lab!r}")
            if k in keys:
                raise CorpusError(f"{cid}: label listed twice {lab!r}")
            keys.add(k)
    return doc["cases"]


def load_cases() -> list[dict[str, Any]]:
    return validate(json.loads(CASES.read_text(encoding="utf-8")))


def _hit(finding: dict[str, Any], file: str, line: int) -> bool:
    return finding["path"] == file and finding["start"] - LINE_WINDOW <= line <= finding["end"] + LINE_WINDOW


def score_case(case: dict[str, Any], findings: list[dict[str, Any]]) -> dict[str, Any]:
    """One case, one-to-one per weakness. `findings` carry weakness_id, path, start, end."""
    out: dict[str, Any] = {w: {"tp": 0, "fp": 0, "fn": 0} for w in WEAKNESSES}
    out["ambiguous_findings"] = 0
    out["missed"] = []
    out["false_positives"] = []
    ambiguous = case.get("ambiguous", [])
    for w in WEAKNESSES:
        remaining = [x for x in case.get("labels", []) if x["weakness_id"] == w]
        for f in (f for f in findings if f["weakness_id"] == w):
            match = next((x for x in remaining if _hit(f, x["file"], x["line"])), None)
            if match is not None:
                remaining.remove(match)
                out[w]["tp"] += 1
            elif any(_hit(f, a["file"], a["line"]) for a in ambiguous):
                out["ambiguous_findings"] += 1
            else:
                out[w]["fp"] += 1
                out["false_positives"].append({"weakness_id": w, "file": f["path"], "line": f["start"]})
        out[w]["fn"] += len(remaining)
        out["missed"] += [{"weakness_id": w, "file": x["file"], "line": x["line"]} for x in remaining]
    return out


def failed_case_score(case: dict[str, Any]) -> dict[str, Any]:
    """A case that could not be scanned scores every labelled instance as a miss (Blueprint 07: failure-inclusive)."""
    out: dict[str, Any] = {w: {"tp": 0, "fp": 0, "fn": 0} for w in WEAKNESSES}
    out["ambiguous_findings"] = 0
    out["missed"] = [{"weakness_id": x["weakness_id"], "file": x["file"], "line": x["line"]} for x in case.get("labels", [])]
    out["false_positives"] = []
    for x in case.get("labels", []):
        out[x["weakness_id"]]["fn"] += 1
    return out


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    if n == 0:
        return None
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (round(max(0.0, centre - half), 3), round(min(1.0, centre + half), 3))


def _rate(k: int, n: int) -> dict[str, Any]:
    return {"value": None if n == 0 else round(k / n, 3), "k": k, "n": n, "wilson95": wilson(k, n)}


def summarise(per_case: list[dict[str, Any]]) -> dict[str, Any]:
    by: dict[str, Any] = {}
    for w in WEAKNESSES:
        tp, fp, fn = (sum(c[w][k] for c in per_case) for k in ("tp", "fp", "fn"))
        by[w] = {"labelled": tp + fn, "tp": tp, "fp": fp, "fn": fn, "precision": _rate(tp, tp + fp), "recall": _rate(tp, tp + fn)}
    return by


def _dir(case: dict[str, Any]) -> Path:
    return SOURCES / case["id"]


def fetch() -> int:
    """Download every pinned tree once (network). Records tree digests; a changed digest on re-fetch is a failure."""
    digests: dict[str, str] = json.loads(DIGESTS.read_text()) if DIGESTS.exists() else {}
    cases = load_cases()

    def one(c: dict[str, Any]) -> tuple[str, str | None, str | None]:
        d = _dir(c)
        try:
            if not d.exists():
                slug = re.sub(r"^https://github\.com/|\.git$", "", c["repository"])
                ossf._download(slug, c["commit"], d)
            return c["id"], ossf.tree_digest(d), None
        except Exception as e:  # noqa: BLE001  reported, never silent
            return c["id"], None, str(e)

    failed = 0
    with ThreadPoolExecutor(max_workers=2) as pool:
        for cid, digest, err in pool.map(one, cases):
            want = digests.get(cid)
            if err or (want is not None and want != digest):
                failed += 1
                print(f"FAILED {cid}: {err or 'tree digest differs from the recorded one'}", file=sys.stderr)
            elif digest:
                digests[cid] = digest
    DIGESTS.write_text(json.dumps(digests, indent=1, sort_keys=True) + "\n")
    print(f"fetched {len(cases)} cases; {failed} failed")
    return failed


def scan(semgrep: str, rules: Path, target: Path) -> tuple[list[dict[str, Any]], str | None]:
    p = subprocess.run([semgrep, "scan", "--config", str(rules), "--json", "--metrics=off", "--disable-version-check",
                        "--no-git-ignore", "--timeout", "20", str(target)], capture_output=True, text=True, timeout=900, check=False)
    if p.returncode not in (0, 1):
        return [], f"exit {p.returncode}: {p.stderr[-300:]}"
    try:
        found = []
        for r in json.loads(p.stdout)["results"]:
            wk = re.search(r"wk-(\d+)", r["check_id"])
            found.append({"weakness_id": f"WK-{wk.group(1)}" if wk else r["check_id"],
                          "path": Path(r["path"]).relative_to(target).as_posix(),
                          "start": r["start"]["line"], "end": r["end"]["line"]})
        return found, None
    except (ValueError, KeyError, TypeError) as exc:
        return [], f"unreadable tool output: {type(exc).__name__}"


def run(semgrep: str, rules: Path, cache: Path | None = None) -> dict[str, Any]:
    """`cache` keeps finished cases so an interrupted run resumes; delete it to rescan."""
    results: list[dict[str, Any]] = []
    for c in load_cases():
        f = cache / f"{c['id']}.json" if cache else None
        if f is not None and f.exists():
            results.append(json.loads(f.read_text()))
            continue
        if not _dir(c).exists():
            r: dict[str, Any] = {"id": c["id"], "status": "sources_missing"}
        else:
            found, err = scan(semgrep, rules, _dir(c))
            r = {"id": c["id"], "status": "tool_error", "detail": err} if err else \
                {"id": c["id"], "status": "ok", "findings": len(found), "score": score_case(c, found)}
        if f is not None and r["status"] == "ok":
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(r))
        results.append(r)
    ok = [r for r in results if r["status"] == "ok"]
    by_id = {c["id"]: c for c in load_cases()}
    for r in results:  # a failed scan is a miss for every label in the case, never silently dropped
        if r["status"] != "ok":
            r["score"] = failed_case_score(by_id[r["id"]])
    scored_all = [r["score"] for r in results]
    return {"dataset": "express-config-corpus@1", "line_window": LINE_WINDOW, "cases_total": len(results), "cases_scanned": len(ok),
            "cases_sources_missing": sum(r["status"] == "sources_missing" for r in results),
            "cases_tool_error": sum(r["status"] == "tool_error" for r in results),
            "ambiguous_findings": sum(r["score"]["ambiguous_findings"] for r in ok),
            "by_weakness": summarise(scored_all),
            "missed": [dict(m, case=r["id"]) for r in results for m in r["score"]["missed"]],
            "false_positives": [dict(m, case=r["id"]) for r in ok for m in r["score"]["false_positives"]],
            "results": results}


if __name__ == "__main__":
    if sys.argv[1:2] == ["fetch"]:
        sys.exit(1 if fetch() else 0)
    if sys.argv[1:2] == ["run"] and len(sys.argv) >= 4:
        rep = run(sys.argv[2], Path(sys.argv[3]), Path(sys.argv[5]) if len(sys.argv) > 5 else None)
        print(json.dumps({k: v for k, v in rep.items() if k != "results"}, indent=1))
        Path(sys.argv[4] if len(sys.argv) > 4 else "express-corpus-report.json").write_text(json.dumps(rep, indent=1) + "\n")
    else:
        sys.exit("usage: python -m tracex_eval.express_corpus fetch | run <semgrep> <rules-dir> [report.json] [cache-dir]")
