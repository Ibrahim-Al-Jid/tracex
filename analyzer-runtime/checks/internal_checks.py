#!/usr/bin/python3
"""TOOL-003 internal reviewed checks. Runs inside the analyzer sandbox: standard library only, reads /work/src.

Checks (each has a capability, fixtures and a weakness record in the repository):
  ic.npm.lifecycle-script           package.json defines preinstall, install or postinstall
  ic.npm.unpinned-dependency-range  a dependency range is "*", "latest", "x" or empty
Output: {"results": [{check_id, path, start, end}], "scanned": [paths], "parse_errors": [paths]}.
Reports locators only, never file content.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

LIFECYCLE = ("preinstall", "install", "postinstall")
DEP_SECTIONS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
UNPINNED = {"*", "latest", "x", ""}
SKIP_DIRS = {"node_modules", ".git"}


def _line_of(lines: list[str], key: str, after: int) -> int:
    pat = re.compile(r'^\s*"' + re.escape(key) + r'"\s*:')
    for i in range(max(after, 0), len(lines)):
        if pat.match(lines[i]):
            return i + 1
    return max(after, 0) + 1


def check_package(rel: str, text: str) -> tuple[list[dict], bool]:
    try:
        doc = json.loads(text)
    except ValueError:
        return [], False
    if not isinstance(doc, dict):
        return [], True
    lines = text.splitlines()
    out: list[dict] = []
    scripts = doc.get("scripts")
    if isinstance(scripts, dict):
        base = _line_of(lines, "scripts", 0) - 1
        for name in LIFECYCLE:
            if name in scripts:
                ln = _line_of(lines, name, base)
                out.append({"check_id": "ic.npm.lifecycle-script", "path": rel, "start": ln, "end": ln})
    for section in DEP_SECTIONS:
        deps = doc.get(section)
        if not isinstance(deps, dict):
            continue
        base = _line_of(lines, section, 0) - 1
        for name, rng in deps.items():
            if isinstance(rng, str) and rng.strip().lower() in UNPINNED:
                ln = _line_of(lines, name, base)
                out.append({"check_id": "ic.npm.unpinned-dependency-range", "path": rel, "start": ln, "end": ln})
    return out, True


def main(src: Path, dest: Path) -> int:
    results: list[dict] = []
    scanned: list[str] = []
    bad: list[str] = []
    for p in sorted(src.rglob("package.json")):
        rel = p.relative_to(src)
        if SKIP_DIRS & set(rel.parts) or p.is_symlink() or not p.is_file():
            continue
        found, parsed = check_package(rel.as_posix(), p.read_text(encoding="utf-8", errors="replace"))
        (scanned if parsed else bad).append(rel.as_posix())
        results += found
    dest.write_text(json.dumps({"results": results, "scanned": scanned, "parse_errors": bad}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2])))
