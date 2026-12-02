"""Lockfile detection and npm lockfile inventory (package-lock.json v1, v2, v3).

OSV-Scanner does the advisory matching and reads the lockfile itself; this module decides whether the dependency
task applies at all and records what was inventoried, so the report can say "N packages from M lockfiles" or
"no lockfile, dependency task skipped" from our own evidence. It only reads JSON: nothing is executed.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import PurePosixPath

NPM_LOCKFILES = ("package-lock.json", "npm-shrinkwrap.json")
OTHER_LOCKFILES = ("yarn.lock", "pnpm-lock.yaml")  # matched by OSV-Scanner; not inventoried here
SUPPORTED = NPM_LOCKFILES + OTHER_LOCKFILES


class LockfileError(ValueError):
    pass


@dataclass(frozen=True)
class Inventory:
    path: str
    lockfile_version: int
    packages: tuple[tuple[str, str], ...]  # sorted, unique (name, version)


def is_lockfile(path: str) -> bool:
    parts = PurePosixPath(path).parts
    return parts[-1] in SUPPORTED and "node_modules" not in parts[:-1]


def find_lockfiles(paths: list[str]) -> list[str]:
    return sorted(p for p in paths if is_lockfile(p))


def parse_npm_lock(path: str, text: str) -> Inventory:
    try:
        doc = json.loads(text)
    except ValueError as exc:
        raise LockfileError(f"{path}: not valid JSON") from exc
    if not isinstance(doc, dict):
        raise LockfileError(f"{path}: unexpected top level")
    version = doc.get("lockfileVersion", 1)
    if version not in (1, 2, 3):
        raise LockfileError(f"{path}: unsupported lockfileVersion {version!r}")
    found: set[tuple[str, str]] = set()
    if version in (2, 3) and isinstance(doc.get("packages"), dict):
        for key, info in doc["packages"].items():
            if not key or not isinstance(info, dict) or info.get("link"):
                continue  # "" is the root project; links point at workspace folders
            name = info.get("name") or key.rsplit("node_modules/", 1)[-1]
            if isinstance(info.get("version"), str) and "node_modules/" in key:
                found.add((name, info["version"]))
    else:  # v1, and v2 files that also carry the v1 tree
        _walk_v1(doc.get("dependencies"), found)
    return Inventory(path, version, tuple(sorted(found)))


def _walk_v1(deps: object, found: set[tuple[str, str]]) -> None:
    if not isinstance(deps, dict):
        return
    for name, info in deps.items():
        if isinstance(info, dict):
            if isinstance(info.get("version"), str):
                found.add((name, info["version"]))
            _walk_v1(info.get("dependencies"), found)
