"""Untouched reserve for the Express configuration corpus (R1.4, split version 2).

The holdout of split version 1 is spent for WK-015 and WK-016 (``holdout-spent.json``). A gate on those rules needs cases nobody
has read against the rules. This module builds that reserve: new repositories, chosen without looking at any rule result,
pinned to a commit, with no label.

Selection (outcome-blind, reproducible from the candidate file):
1. ``discover`` lists candidate repositories from GitHub repository search (not forks, a permissive licence, JavaScript or
   TypeScript, under 30 MB) and writes them to ``reserve-candidates.json``.
2. ``select`` drops every repository already in ``cases.json`` and orders the rest by
   ``sha256("tracex-express-reserve-v2:" + owner/repo)``.
3. ``build`` walks that order. A repository is kept when its pinned tree has an ``express`` dependency in a package.json and at
   least one line that a text search for the four weaknesses would list (the same patterns as the blind sheet). That mirrors how
   the first corpus was selected (a text search, not Semgrep). No rule is run and no label is read.

The result is ``reserve-manifest.json``. It holds no label. Labels come from two readers who see neither each other's
judgement nor any Semgrep output (``docs/foundation/evaluation-reserve.md``), and only then can the reserve be scored.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from tracex_eval import express_corpus as ec
from tracex_eval import ossf, split
from tracex_eval.blind_sheet import EXT, PATTERNS, SKIP

MANIFEST = ec.ROOT / "reserve-manifest.json"
CANDIDATES = ec.ROOT / "reserve-candidates.json"
SOURCES = ec.ROOT / "reserve-sources"
VERSION = 2
SALT = "tracex-express-reserve-v2:"
SPDX = {"MIT": "MIT", "Apache-2.0": "Apache-2.0", "ISC": "ISC", "BSD-2-Clause": "BSD", "BSD-3-Clause": "BSD"}
MAX_KB = 30_000
_SLUG = re.compile(r"[\w.-]+/[\w.-]+")


class ReserveError(ValueError):
    pass


def slug_of(repository: str) -> str:
    return re.sub(r"^https://github\.com/|\.git$", "", repository)


def case_id(slug: str) -> str:
    return slug.replace("/", "__")


def order_key(slug: str) -> str:
    return hashlib.sha256((SALT + slug.lower()).encode()).hexdigest()


def select(candidates: list[dict[str, Any]], taken: set[str]) -> list[dict[str, Any]]:
    """Candidates not already in the corpus, in the committed outcome-blind order. `taken` are lower-case owner/repo slugs."""
    seen: set[str] = set()
    pool = []
    for c in candidates:
        s = c["full_name"].lower()
        if s in taken or s in seen or not _SLUG.fullmatch(c["full_name"]) or c.get("license") not in SPDX or c.get("fork"):
            continue
        if c.get("size_kb", 0) > MAX_KB or c.get("archived"):
            continue
        seen.add(s)
        pool.append(c)
    return sorted(pool, key=lambda c: order_key(c["full_name"]))


def corpus_slugs() -> set[str]:
    return {slug_of(c["repository"]).lower() for c in ec.load_cases()}


def text_hits(root: Path, limit: int = 1000) -> int:
    """Lines a text search for the four weaknesses would list. Same patterns and skips as the blind sheet; no rule is run."""
    n = 0
    for f in sorted(p for p in root.rglob("*") if p.is_file() and p.suffix in EXT):
        rel = f.relative_to(root).as_posix()
        if SKIP.search(rel) or f.stat().st_size > 1_000_000:
            continue
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            if any(rx.search(line) for rx in PATTERNS.values()):
                n += 1
                if n >= limit:
                    return n
    return n


def uses_express(root: Path) -> bool:
    for f in root.rglob("package.json"):
        rel = f.relative_to(root).as_posix()
        if SKIP.search(rel):
            continue
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if isinstance(doc, dict) and any("express" in (doc.get(k) or {}) for k in ("dependencies", "devDependencies")):
            return True
    return False


def validate(doc: Any) -> list[dict[str, Any]]:
    """Check the committed manifest: no label anywhere, no repository from the corpus, full shas, permissive licences."""
    if not isinstance(doc, dict) or doc.get("version") != VERSION or not isinstance(doc.get("cases"), list):
        raise ReserveError("reserve-manifest.json must be an object with version 2 and a cases list")
    if doc.get("status") not in ("unlabelled", "labelled"):
        raise ReserveError("status must be unlabelled or labelled")
    taken, seen = corpus_slugs(), set()
    for c in doc["cases"]:
        s = slug_of(str(c.get("repository", ""))).lower()
        if "labels" in c or "ambiguous" in c:
            raise ReserveError(f"{c.get('id')}: the manifest holds no labels; they live in reserve-labels.json")
        if not ec._REPO.fullmatch(str(c.get("repository", ""))) or c.get("id") != case_id(slug_of(c["repository"])):
            raise ReserveError(f"bad repository or id: {c.get('id')!r}")
        if s in taken or s in seen:
            raise ReserveError(f"{c['id']}: already in the corpus or listed twice")
        seen.add(s)
        if not ec._SHA.fullmatch(str(c.get("commit", ""))) or c.get("license") not in ec.PERMISSIVE:
            raise ReserveError(f"{c['id']}: commit must be a full sha and the licence permissive")
    return doc["cases"]


def load() -> dict[str, Any]:
    doc = json.loads(MANIFEST.read_text(encoding="utf-8"))
    validate(doc)
    return doc


def _api(url: str) -> Any:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "tracex-eval"}
    token = os.environ.get("TRACEX_EVAL_GITHUB_TOKEN")  # optional: only raises the search limit; it is never written anywhere
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def discover(pushed_after: str, licenses: tuple[str, ...] = tuple(SPDX), pages: int = 3, pause: float | None = None) -> list[dict[str, Any]]:
    """Network. Repository search: 10 requests a minute unauthenticated, 30 with TRACEX_EVAL_GITHUB_TOKEN, so it waits between calls."""
    out: list[dict[str, Any]] = []
    if pause is None:
        pause = 2.5 if os.environ.get("TRACEX_EVAL_GITHUB_TOKEN") else 7.0
    for spdx in licenses:
        for lang in ("JavaScript", "TypeScript"):
            for page in range(1, pages + 1):
                q = f"express language:{lang} license:{spdx.lower()} fork:false archived:false size:<{MAX_KB} pushed:>{pushed_after}"
                url = "https://api.github.com/search/repositories?" + urllib.parse.urlencode(
                    {"q": q, "sort": "updated", "order": "desc", "per_page": 100, "page": page})
                items = _api(url).get("items", [])
                time.sleep(pause)
                out += [{"full_name": i["full_name"], "license": SPDX.get((i.get("license") or {}).get("spdx_id")),
                         "fork": i["fork"], "archived": i["archived"], "size_kb": i["size"], "pushed_at": i["pushed_at"],
                         "default_branch": i["default_branch"]} for i in items]
                if len(items) < 100:
                    break
    return out


def pin(slug: str) -> str:
    p = subprocess.run(["git", "ls-remote", f"https://github.com/{slug}.git", "HEAD"], capture_output=True, text=True,
                       timeout=60, check=False)
    sha = p.stdout.split("\t")[0] if p.returncode == 0 else ""
    if not ec._SHA.fullmatch(sha):
        raise ReserveError(f"{slug}: could not read the head commit")
    return sha


def build(candidates: list[dict[str, Any]], want: int, attempts: int) -> dict[str, Any]:
    order = select(candidates, corpus_slugs())[:attempts]
    SOURCES.mkdir(parents=True, exist_ok=True)

    def one(c: dict[str, Any]) -> dict[str, Any] | None:
        slug = c["full_name"]
        dest = SOURCES / case_id(slug)
        try:
            side = SOURCES / (dest.name + ".sha")  # the commit a cached tree was fetched at, so a re-run does not ask again
            if dest.exists() and side.exists():
                sha = side.read_text().strip()
            else:
                sha = pin(slug)
                if dest.exists():
                    raise ReserveError(f"{slug}: a tree is cached without its commit; delete it and re-run")
                ossf._download(slug, sha, dest)
                side.write_text(sha + "\n")
            if not uses_express(dest):
                return None
            n = text_hits(dest)
            if n == 0:
                return None
            return {"id": case_id(slug), "repository": f"https://github.com/{slug}.git", "commit": sha,
                    "license": SPDX[c["license"]], "tree_sha256": ossf.tree_digest(dest), "text_search_lines": n}
        except Exception as exc:  # noqa: BLE001  a repository that cannot be fetched is skipped and counted, never guessed
            print(f"skipped {slug}: {exc}", file=sys.stderr)
            return None

    kept: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for r in pool.map(one, order):
            if r is not None and len(kept) < want:
                kept.append(r)
    return {"version": VERSION, "status": "unlabelled", "rule": "see tracex_eval/reserve.py",
            "parent_split": {"version": split.VERSION, "cases_sha256": split.cases_digest()},
            "candidates_considered": len(order), "cases": kept}


def main() -> None:
    a = sys.argv[1:]
    if a[:1] == ["discover"] and len(a) in (2, 3):
        # one licence per call keeps a call under the search rate limit; results are merged into the committed candidate file
        old = json.loads(CANDIDATES.read_text()) if CANDIDATES.exists() else []
        new = discover(a[1], (a[2],) if len(a) == 3 else tuple(SPDX))
        merged = {c["full_name"].lower(): c for c in old + new}
        CANDIDATES.write_text(json.dumps(sorted(merged.values(), key=lambda c: c["full_name"].lower()), indent=1) + "\n")
    elif a[:1] == ["build"] and len(a) == 3:
        doc = build(json.loads(CANDIDATES.read_text()), int(a[1]), int(a[2]))
        validate(doc)
        MANIFEST.write_text(json.dumps(doc, indent=1) + "\n")
        print(f"kept {len(doc['cases'])} of {doc['candidates_considered']} considered")
    else:
        sys.exit("usage: python -m tracex_eval.reserve discover <pushed-after YYYY-MM-DD> [spdx] | build <keep> <attempts>")


if __name__ == "__main__":
    main()
