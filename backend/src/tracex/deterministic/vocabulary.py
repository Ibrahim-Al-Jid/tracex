"""The vocabularies the detection checks read, as data instead of code: ecosystems, their lockfiles and directories.

One file for all ecosystems rather than one per ecosystem: four ecosystems are a few dozen names a person edits in one
place, and per-ecosystem files would only ever change together. It is read once per tree and validated on load.

A missing or malformed file stops the service instead of falling back to a list in Python. A list in code is what this
replaces, so a fallback would keep it alive and the move would prove nothing.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from tracex.core.limits import repo_root

ECOSYSTEMS_FILE = Path("catalog") / "ecosystems.json"


class VocabularyError(RuntimeError):
    """``catalog/ecosystems.json`` is missing or wrong. The service does not start on a vocabulary it could not read."""


@dataclass(frozen=True)
class Ecosystems:
    document: dict[str, Any]
    lockfiles: dict[str, tuple[str, ...]]  # ecosystem id -> the lockfile names it writes
    formats: dict[str, str]  # lockfile name -> the format the reader parses it as
    dependency_keys: tuple[str, ...]  # the package.json keys a declared dependency can appear under
    dependency_dirs: frozenset[str]  # directories that hold installed copies, never first-party source

    @property
    def supported(self) -> tuple[str, ...]:
        """Every lockfile name the engine knows, in the order the file lists its ecosystems."""
        return tuple(name for names in self.lockfiles.values() for name in names)

    def ecosystem_of(self, lockfile: str) -> str | None:
        """The ecosystem a lockfile name belongs to, or None for a name the engine does not know."""
        for ecosystem, names in self.lockfiles.items():
            if lockfile in names:
                return ecosystem
        return None

    def format_of(self, lockfile: str) -> str | None:
        """The format the reader parses a lockfile as, or None for a name the engine does not know."""
        return self.formats.get(lockfile)

    def digest(self) -> str:
        """Identity of this vocabulary, for a cache key: an edit to the file changes what a tool run is made from."""
        return hashlib.sha256(json.dumps(self.document, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _strings(value: object, where: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
        raise VocabularyError(f"{ECOSYSTEMS_FILE.as_posix()}: {where} is not a list of names")
    return tuple(value)


def _read(path: Path) -> Ecosystems:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise VocabularyError(f"{ECOSYSTEMS_FILE.as_posix()}: {exc}") from exc
    except ValueError as exc:
        raise VocabularyError(f"{ECOSYSTEMS_FILE.as_posix()}: not valid JSON: {exc}") from exc
    if not isinstance(document, dict):
        raise VocabularyError(f"{ECOSYSTEMS_FILE.as_posix()}: the top level is not an object")
    entries = document.get("ecosystems")
    if not isinstance(entries, list) or not entries:
        raise VocabularyError(f"{ECOSYSTEMS_FILE.as_posix()}: ecosystems is missing or empty")
    lockfiles: dict[str, tuple[str, ...]] = {}
    formats: dict[str, str] = {}
    owner: dict[str, str] = {}
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str) or not entry["id"]:
            raise VocabularyError(f"{ECOSYSTEMS_FILE.as_posix()}: an ecosystem has no id")
        if entry["id"] in lockfiles:
            raise VocabularyError(f"{ECOSYSTEMS_FILE.as_posix()}: ecosystem {entry['id']} is listed twice")
        listed = entry.get("lockfiles")
        if not isinstance(listed, list) or not listed:
            raise VocabularyError(f"{ECOSYSTEMS_FILE.as_posix()}: {entry['id']} lists no lockfile")
        names: list[str] = []
        for item in listed:
            if not isinstance(item, dict):
                raise VocabularyError(f"{ECOSYSTEMS_FILE.as_posix()}: {entry['id']} has a lockfile that is not an object")
            name, fmt = item.get("name"), item.get("format")
            if not isinstance(name, str) or not name or not isinstance(fmt, str) or not fmt:
                raise VocabularyError(f"{ECOSYSTEMS_FILE.as_posix()}: {entry['id']} has a lockfile with no name or format")
            # Two ecosystems claiming one file name would make the parser depend on which entry is read first.
            if name in owner:
                raise VocabularyError(f"{ECOSYSTEMS_FILE.as_posix()}: {name} is in {owner[name]} and {entry['id']}")
            owner[name] = entry["id"]
            names.append(name)
            formats[name] = fmt
        lockfiles[entry["id"]] = tuple(names)
    keys = _strings(document.get("dependency_keys"), "dependency_keys")
    dirs = _strings(document.get("dependency_dirs"), "dependency_dirs")
    return Ecosystems(document=document, lockfiles=lockfiles, formats=formats, dependency_keys=keys,
                      dependency_dirs=frozenset(dirs))


@lru_cache(maxsize=8)
def _cached(path: str, size: int, mtime_ns: int) -> Ecosystems:  # size and mtime only key the memo
    return _read(Path(path))


def ecosystems(root: Path | None = None) -> Ecosystems:
    """The ecosystem vocabulary for a tree, read once per file version."""
    path = (root or repo_root()) / ECOSYSTEMS_FILE
    try:
        stat = path.stat()
    except OSError as exc:
        raise VocabularyError(f"{ECOSYSTEMS_FILE.as_posix()}: {exc}") from exc
    return _cached(str(path), stat.st_size, stat.st_mtime_ns)
