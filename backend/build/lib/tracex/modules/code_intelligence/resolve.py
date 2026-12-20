"""Relative import resolution, the second pass of the index.

An import that names a file inside the snapshot is resolved against the snapshot's own paths; one that does not
stays unresolved with its reason, and nothing is read from outside the archive.
"""
from __future__ import annotations

import posixpath

EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".json")


def resolve_relative(path: str, spec: str, known: set[str]) -> str | None:
    base = posixpath.normpath(posixpath.join(posixpath.dirname(path), spec))
    if base.startswith("../") or base == "..":
        return None
    candidates = [base]
    if base.endswith((".js", ".mjs", ".cjs")):
        stem = base.rsplit(".", 1)[0]
        candidates += [stem + ".ts", stem + ".tsx"]
    candidates += [base + e for e in EXTENSIONS] + [posixpath.join(base, "index" + e) for e in EXTENSIONS]
    for c in candidates:
        if c in known:
            return c
    return None
