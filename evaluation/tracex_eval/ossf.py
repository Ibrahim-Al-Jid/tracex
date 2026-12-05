"""OpenSSF CVE Benchmark harness (datasets/ossf-cve-benchmark). `fetch` needs network once; `run` is offline.

Two scopes: the whole benchmark (223 cases, 2.9 GB of source) and the committed subset (`subset.json`, 14 cases, 0.2 MB of
source). The subset is the default for everyday work; the whole benchmark is for a full score before a release.

Per CVE: run the TraceX Semgrep rules on the vulnerable and the fixed commit. A labelled weakness is found when a
finding is in its file (`file_hit`) and within LINE_WINDOW lines of its line (`line_hit`), and the counts are kept per
labelled instance (`weaknesses_total`, `weaknesses_file_hit`, `weaknesses_line_hit`), not only per case. The case-level
`file_hit` and `line_hit` say the case was detected at all; they are not a detection rate, because a case can label two
distinct instances and a run that finds one of them is not a full detection. Clean = no finding at all in the fixed
commit. Nothing is estimated: every number in the report comes from a tool run recorded in it.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1] / "datasets" / "ossf-cve-benchmark"
SOURCES = ROOT / "sources"
DIGESTS = ROOT / "sources.digests.json"
SUBSET = ROOT / "subset.json"
LINE_WINDOW = 3
MAX_TAR_BYTES = 200 * 1024 * 1024
# What one archive may expand to. The compressed cap above bounds the download; these bound the extraction, so a
# small archive of highly compressible bytes cannot fill the disk one member at a time.
MAX_MEMBER_BYTES = 32 * 1024 * 1024
MAX_EXTRACTED_BYTES = 512 * 1024 * 1024
EXTRACT_CHUNK = 1 << 20


_COMMIT = re.compile(r"[0-9a-f]{7,40}")
_CWE = re.compile(r"CWE-[0-9]+")


def _case_error(path: Path, detail: str) -> ValueError:
    return ValueError(f"{path.name}: {detail}")


def _validate_case(path: Path, doc: Any) -> dict[str, Any]:
    """Check one vendored case before anything reads it, so a bad file names itself instead of raising a KeyError
    somewhere inside the scan pool."""
    if not isinstance(doc, dict):
        raise _case_error(path, "not a JSON object")
    if not isinstance(doc.get("CVE"), str) or not doc["CVE"]:
        raise _case_error(path, "CVE must be a non-empty string")
    if not isinstance(doc.get("repository"), str) or not re.fullmatch(r"https://github\.com/[\w.-]+/[\w.-]+\.git",
                                                                      doc["repository"]):
        raise _case_error(path, "repository must be a https://github.com/<owner>/<repo>.git URL")
    cwes = doc.get("CWEs")
    # An empty list is legitimate: some vendored cases name no CWE, which the report reads as out of rule scope.
    if not isinstance(cwes, list) or not all(isinstance(w, str) and _CWE.fullmatch(w) for w in cwes):
        raise _case_error(path, "CWEs must be a list of CWE ids")
    for side in ("prePatch", "postPatch"):
        block = doc.get(side)
        if not isinstance(block, dict) or not isinstance(block.get("commit"), str) or not _COMMIT.fullmatch(block["commit"]):
            raise _case_error(path, f"{side}.commit must be a 7 to 40 character lowercase hex id")
    weaknesses = doc["prePatch"].get("weaknesses", [])
    if not isinstance(weaknesses, list):
        raise _case_error(path, "prePatch.weaknesses must be a list")
    for w in weaknesses:
        location = w.get("location") if isinstance(w, dict) else None
        if (not isinstance(location, dict) or not isinstance(location.get("file"), str) or not location["file"]
                or not isinstance(location.get("line"), int) or isinstance(location.get("line"), bool)
                or location["line"] < 1):
            raise _case_error(path, "every weakness needs location.file and a line of 1 or more")
    return doc


def load_cases(subset: bool = False) -> list[dict[str, Any]]:
    cases = [_validate_case(p, json.loads(p.read_text())) for p in sorted((ROOT / "CVEs").glob("*.json"))]
    if subset:
        keep = set(load_subset())
        unknown = keep - {c["CVE"] for c in cases}
        if unknown:
            raise ValueError(f"subset.json names cases the benchmark does not have: {sorted(unknown)}")
        cases = [c for c in cases if c["CVE"] in keep]
    return cases


def load_subset() -> list[str]:
    """The committed small scope. Ids are validated against the vendored metadata, so a typo fails loudly."""
    doc = json.loads(SUBSET.read_text())
    ids = [c["cve"] for c in doc["cases"]]
    if len(set(ids)) != len(ids):
        raise ValueError("subset.json lists a case twice")
    return ids


def _slug(case: dict[str, Any]) -> str:
    return re.sub(r"^https://github\.com/|\.git$", "", case["repository"])


def _dir(case: dict[str, Any], side: str) -> Path:
    return SOURCES / case["CVE"] / side


def tree_digest(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file() and not p.is_symlink():
            h.update(p.relative_to(root).as_posix().encode() + b"\0" + hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def _download(slug: str, commit: str, dest: Path) -> None:
    url = f"https://codeload.github.com/{slug}/tar.gz/{commit}"
    with urllib.request.urlopen(url, timeout=120) as r:
        data = r.read(MAX_TAR_BYTES + 1)
    if len(data) > MAX_TAR_BYTES:
        raise ValueError(f"{slug}@{commit}: archive larger than {MAX_TAR_BYTES} bytes")
    part = dest.with_name(dest.name + ".part")  # extracted aside, then renamed: an interrupted fetch never leaves a half tree
    shutil.rmtree(part, ignore_errors=True)
    part.mkdir(parents=True)
    try:
        _extract(tf_bytes=data, part=part, slug=slug, commit=commit)
    except BaseException:
        shutil.rmtree(part, ignore_errors=True)  # a refused or interrupted archive keeps nothing
        raise
    part.rename(dest)


def _extract(tf_bytes: bytes, part: Path, slug: str, commit: str) -> None:
    extracted = 0
    with tarfile.open(fileobj=io.BytesIO(tf_bytes), mode="r:gz") as tf:
        for m in tf.getmembers():
            parts = Path(m.name).parts[1:]  # drop the "<repo>-<sha>/" prefix
            if not parts or ".." in parts or not (m.isfile() or m.isdir()):
                continue  # links and special files are never extracted
            target = part.joinpath(*parts)
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            if m.size > MAX_MEMBER_BYTES:
                raise ValueError(f"{slug}@{commit}: {m.name} is larger than {MAX_MEMBER_BYTES} bytes")
            extracted += m.size
            if extracted > MAX_EXTRACTED_BYTES:
                raise ValueError(f"{slug}@{commit}: the archive expands past {MAX_EXTRACTED_BYTES} bytes")
            target.parent.mkdir(parents=True, exist_ok=True)
            f = tf.extractfile(m)
            if f is None:
                continue
            written = 0
            with target.open("wb") as out:  # streamed, so the caps are on what was written and not on a declared size
                while chunk := f.read(EXTRACT_CHUNK):
                    written += len(chunk)
                    if written > MAX_MEMBER_BYTES or extracted - m.size + written > MAX_EXTRACTED_BYTES:
                        raise ValueError(f"{slug}@{commit}: {m.name} expands past its cap")
                    out.write(chunk)


def _fetch_one(job: tuple[dict[str, Any], str, str]) -> tuple[str, str, str | None, str | None]:
    c, side, commit = job
    d = _dir(c, side)
    try:
        if not d.exists():
            _download(_slug(c), commit, d)
        return c["CVE"], side, tree_digest(d), None
    except Exception as e:  # noqa: BLE001  recorded in the report, never silent
        return c["CVE"], side, None, str(e)


def fetch(subset: bool = False) -> int:
    digests: dict[str, dict[str, str]] = json.loads(DIGESTS.read_text()) if DIGESTS.exists() else {}
    cases = load_cases(subset)
    jobs = [(c, side, c[key]["commit"]) for c in cases for side, key in (("pre", "prePatch"), ("post", "postPatch"))]
    failed = 0
    with ThreadPoolExecutor(max_workers=2) as pool:
        for cve, side, digest, err in pool.map(_fetch_one, jobs):
            want = digests.get(cve, {}).get(side)
            if err or (want is not None and want != digest):
                failed += 1
                print(f"FAILED {cve} {side}: {err or 'tree digest differs from the recorded one'}", file=sys.stderr)
            elif digest:
                digests.setdefault(cve, {})[side] = digest
    DIGESTS.write_text(json.dumps(digests, indent=1, sort_keys=True) + "\n")
    print(f"fetched {len(cases)} cases; {failed} failed")
    return failed


def scan(semgrep: str, rules: Path, target: Path) -> tuple[list[dict[str, Any]], str | None]:
    # The semgrep binary and paths are this tool's own arguments, not customer input: it is a local evaluation run.
    p = subprocess.run(
        [semgrep, "scan", "--config", str(rules), "--json", "--metrics=off", "--disable-version-check", "--no-git-ignore",
         "--timeout", "20", str(target)], capture_output=True, text=True, timeout=900, check=False)
    if p.returncode not in (0, 1):
        return [], f"exit {p.returncode}: {p.stderr[-300:]}"
    # Output that is not the JSON this harness expects is a tool error for the case, not an exception out of the run:
    # a truncated or interleaved line would otherwise end the whole evaluation instead of one case.
    try:
        results = json.loads(p.stdout)["results"]
        return [{"path": Path(r["path"]).relative_to(target).as_posix(), "line": r["start"]["line"], "rule": r["check_id"]}
                for r in results], None
    except (ValueError, KeyError, TypeError) as exc:
        return [], f"unreadable tool output: {type(exc).__name__}"


def rule_cwes(rules: Path) -> set[str]:
    text = "\n".join(p.read_text() for p in rules.rglob("*.yml"))
    return {f"CWE-{int(m):03d}" for m in re.findall(r"CWE-(\d+)", text)}


def _case(semgrep: str, rules: Path, scope: set[str], c: dict[str, Any]) -> dict[str, Any]:
    if not (_dir(c, "pre").exists() and _dir(c, "post").exists()):
        return {"cve": c["CVE"], "status": "sources_missing"}
    covered = bool(scope & {f"CWE-{int(x.split('-')[1]):03d}" for x in c["CWEs"]})
    pre, e1 = scan(semgrep, rules, _dir(c, "pre"))
    post, e2 = scan(semgrep, rules, _dir(c, "post"))
    if e1 or e2:
        return {"cve": c["CVE"], "status": "tool_error", "detail": e1 or e2}
    locs = c["prePatch"].get("weaknesses", [])
    # Each labelled weakness is scored on its own, so two instances in one case are two chances to miss rather than one
    # chance to hit: a case that labels an instance in a.js and another in b.js is not detected by finding only a.js.
    instances = [{"file": w["location"]["file"], "line": w["location"]["line"],
                  "file_hit": any(f["path"] == w["location"]["file"] for f in pre),
                  "line_hit": any(f["path"] == w["location"]["file"] and abs(f["line"] - w["location"]["line"]) <= LINE_WINDOW
                                  for f in pre)} for w in locs]
    return {"cve": c["CVE"], "status": "ok", "cwe_in_rule_scope": covered, "pre_findings": len(pre), "post_findings": len(post),
            "weaknesses_total": len(instances),
            "weaknesses_file_hit": sum(i["file_hit"] for i in instances),
            "weaknesses_line_hit": sum(i["line_hit"] for i in instances),
            "file_hit": any(i["file_hit"] for i in instances), "line_hit": any(i["line_hit"] for i in instances)}


def run(semgrep: str, rules: Path, limit: int | None = None, cache: Path | None = None, subset: bool = False) -> dict[str, Any]:
    """`cache` (optional) keeps finished cases so an interrupted run resumes; delete it to rescan.

    `subset` scans the committed 14-case subset instead of the whole benchmark; the report records which scope it was.
    """
    scope = rule_cwes(rules)

    def one(c: dict[str, Any]) -> dict[str, Any]:
        f = cache / f"{c['CVE']}.json" if cache else None
        if f is not None and f.exists():
            return json.loads(f.read_text())
        r = _case(semgrep, rules, scope, c)
        if f is not None:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(r))
        return r

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(one, load_cases(subset)[:limit]))
    ok = [r for r in results if r["status"] == "ok"]
    return {
        "dataset": "ossf-cve-benchmark@91c59fd54b2b768c0f310bb0027d2ac59cdf74d4", "scope": "subset" if subset else "all",
        "line_window": LINE_WINDOW,
        "rule_cwes": sorted(scope), "cases_total": len(results), "cases_scanned": len(ok),
        "cases_sources_missing": sum(r["status"] == "sources_missing" for r in results),
        "cases_tool_error": sum(r["status"] == "tool_error" for r in results),
        "cases_with_cwe_in_rule_scope": sum(r.get("cwe_in_rule_scope", False) for r in ok),
        "line_hits": sum(r["line_hit"] for r in ok), "file_hits": sum(r["file_hit"] for r in ok),
        "weaknesses_total": sum(r.get("weaknesses_total", 0) for r in ok),
        "weaknesses_file_hit": sum(r.get("weaknesses_file_hit", 0) for r in ok),
        "weaknesses_line_hit": sum(r.get("weaknesses_line_hit", 0) for r in ok),
        "fixed_commits_with_any_finding": sum(r["post_findings"] > 0 for r in ok),
        "vulnerable_commits_with_any_finding": sum(r["pre_findings"] > 0 for r in ok),
        "results": results,
    }


if __name__ == "__main__":
    if sys.argv[1:2] == ["fetch"]:
        sys.exit(1 if fetch(subset=sys.argv[2:3] == ["subset"]) else 0)
    if sys.argv[1:2] == ["run"]:
        sel = sys.argv[4] if len(sys.argv) > 4 else "all"
        report = run(sys.argv[2], Path(sys.argv[3]), int(sel) if sel.isdigit() else None,
                     Path(sys.argv[6]) if len(sys.argv) > 6 else None, subset=sel == "subset")
        print(json.dumps({k: v for k, v in report.items() if k != "results"}, indent=1))
        Path(sys.argv[5] if len(sys.argv) > 5 else "ossf-report.json").write_text(json.dumps(report, indent=1) + "\n")
    else:
        sys.exit("usage: python -m tracex_eval.ossf fetch [subset] | run <semgrep> <rules-dir> "
                 "[limit|all|subset] [report.json] [cache-dir]")
