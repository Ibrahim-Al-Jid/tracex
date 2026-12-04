"""Blind candidate sheet for the second label reader (R1.4, adjudication protocol).

Lists every line in a case's sources that a reader must judge for the four configuration weaknesses, WITHOUT labels and
WITHOUT any Semgrep result, so the second reader is independent of both. The search is deliberately broader than the one
used for the first labels (it also lists every `session(`, `cors(` and `errorhandler` call, so options held in a variable or
written as `secure: !!flag` are visible), and it skips the same paths Semgrep skips (tests, node_modules, minified files).

    python -m tracex_eval.blind_sheet holdout > sheet.csv     # or: development | reserve | all
"""

from __future__ import annotations

import csv
import re
import sys
from pathlib import Path

from tracex_eval import express_corpus as ec
from tracex_eval import split

PATTERNS = {
    "cookie/session": re.compile(r"\bsecure\s*:|\bhttpOnly\s*:|\bsession\s*\(|\bcookieSession\s*\(|\bcookie\s*:\s*\{|\bsameSite\s*:"),
    "cors": re.compile(r"\bcors\s*\(|\borigin\s*:|\bcredentials\s*:|Access-Control-Allow-(Origin|Credentials)"),
    "errorhandler": re.compile(r"errorhandler|errorHandler"),
}
SKIP = re.compile(r"(^|/)(node_modules|\.git|dist|build|coverage|test|tests|__tests__|spec)(/|$)|\.min\.js$|\.map$|\.test\.|\.spec\.")
EXT = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".json"}


def rows(case_ids: list[str], sources: Path | None = None):
    for cid in case_ids:
        root = (sources or ec.SOURCES) / cid
        for f in sorted(p for p in root.rglob("*") if p.is_file() and p.suffix in EXT):
            rel = f.relative_to(root).as_posix()
            if SKIP.search(rel) or f.stat().st_size > 1_000_000:
                continue
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
            for n, line in enumerate(lines, 1):
                for kind, rx in PATTERNS.items():
                    if rx.search(line):
                        yield {"case": cid, "file": rel, "line": n, "kind": kind,
                               "context": " ".join(x.strip() for x in lines[max(0, n - 2):n + 1])[:240],
                               "judgement": "", "weakness_id": "", "note": ""}
                        break


def main() -> None:
    from tracex_eval import reserve

    part = sys.argv[1] if len(sys.argv) > 1 else "holdout"
    w = csv.DictWriter(sys.stdout, fieldnames=["case", "file", "line", "kind", "context", "judgement", "weakness_id", "note"])
    w.writeheader()
    if part == "reserve":
        w.writerows(rows(sorted(c["id"] for c in reserve.load()["cases"]), reserve.SOURCES))
        return
    s = split.load()
    ids = s["development"] + s["holdout"] if part == "all" else s[part]
    w.writerows(rows(sorted(ids)))


if __name__ == "__main__":
    main()
