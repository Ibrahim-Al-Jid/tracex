"""The vocabularies the detection checks read, as data instead of code: ecosystems, their lockfiles, the languages.

One file per vocabulary rather than one per entry: an ecosystem is a few dozen names a person edits in one place, and
per-ecosystem files would only ever change together. Each is read once per tree and validated on load.

A missing or malformed file stops the service instead of falling back to a list in Python. A list in code is what this
replaces, so a fallback would keep it alive and the move would prove nothing.

The language vocabulary lives here rather than in the ingestion package because the registry has to read it: a check
record declares the languages it reads, and a token the vocabulary does not name is a record pointing at nothing
(detection catalogue, step 0.7). The deterministic side may not import a feature package, so the file is read here and
``modules/ingestion/languages`` re-exports what the ingestion side asks for.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Any

from tracex.core.limits import repo_root

ECOSYSTEMS_FILE = Path("catalog") / "ecosystems.json"
LANGUAGES_FILE = Path("catalog") / "languages.json"

#: The languages the scanner analysed before the vocabulary recorded the flag. A file that records no ``analysed``
#: flag at all keeps this set, so the vocabulary landing before the flag cannot change what is scanned.
ANALYSED_LANGUAGES = frozenset({"javascript", "typescript", "python"})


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


# --- the language vocabulary ----------------------------------------------------------------------------------


class LanguagesUnavailable(RuntimeError):
    """``catalog/languages.json`` is missing or wrong. The service does not start on a vocabulary it could not read."""


@dataclass(frozen=True)
class Languages:
    """The language vocabulary for one tree, as the scanner and the registry read it."""

    document: dict[str, Any]
    by_extension: dict[str, str]  # ".tsx" -> "typescript"
    analysed: frozenset[str]  # the languages a snapshot file is analysed in

    @property
    def declared(self) -> tuple[str, ...]:
        """Every token the vocabulary names, in the order the file lists them."""
        return tuple(self.document["languages"])

    @property
    def sentinels(self) -> frozenset[str]:
        """The tokens that name a routing rule rather than a language, such as ``any`` (every file)."""
        return frozenset(name for name, record in self.document["languages"].items()
                         if isinstance(record, dict) and record.get("sentinel") is True)

    def is_declared(self, token: str) -> bool:
        """Whether the vocabulary names this token. A check record may not name one it does not."""
        return token in self.document["languages"]


def _extensions(name: str, record: dict[str, Any], where: str) -> tuple[str, ...]:
    listed = record.get("extensions")
    if record.get("sentinel") is True:
        # A sentinel names every file, so an extension on it would be a claim about which files, and a contradictory
        # one at that. It is also not a language, so it cannot be analysed as source.
        if listed not in (None, []):
            raise LanguagesUnavailable(f"{where}: {name} is a sentinel, so it cannot claim extensions")
        if record.get("analysed") is True:
            raise LanguagesUnavailable(f"{where}: {name} is a sentinel, not a language, so it cannot be analysed")
        return ()
    if not isinstance(listed, list) or not listed:
        raise LanguagesUnavailable(f"{where}: {name} lists no extensions")
    out: list[str] = []
    for item in listed:
        if not isinstance(item, str) or not item.startswith(".") or len(item) < 2:
            raise LanguagesUnavailable(f"{where}: {name} has an extension {item!r} that is not a dotted suffix")
        out.append(item.lower())
    return tuple(out)


def _read_languages(path: Path) -> Languages:
    where = LANGUAGES_FILE.as_posix()
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise LanguagesUnavailable(f"{where}: {exc}") from exc
    except ValueError as exc:
        raise LanguagesUnavailable(f"{where}: not valid JSON: {exc}") from exc
    if not isinstance(document, dict):
        raise LanguagesUnavailable(f"{where}: the top level is not an object")
    entries = document.get("languages")
    if not isinstance(entries, dict) or not entries:
        raise LanguagesUnavailable(f"{where}: languages is missing or empty")
    by_extension: dict[str, str] = {}
    owner: dict[str, str] = {}
    flags: dict[str, Any] = {}
    for name, record in entries.items():
        if not isinstance(record, dict):
            raise LanguagesUnavailable(f"{where}: {name} is not a record, so its extensions cannot be read")
        if "sentinel" in record and not isinstance(record["sentinel"], bool):
            raise LanguagesUnavailable(f"{where}: {name} records sentinel as a value that is not a boolean")
        for extension in _extensions(name, record, where):
            # Two languages claiming one suffix would make the inventory depend on which entry is read first.
            if extension in owner:
                raise LanguagesUnavailable(f"{where}: {extension} is claimed by {owner[extension]} and {name}")
            owner[extension] = name
            by_extension[extension] = name
        flags[name] = record.get("analysed")
    wrong = sorted(name for name, value in flags.items() if value is not None and not isinstance(value, bool))
    if wrong:
        raise LanguagesUnavailable(
            f"{where}: {', '.join(wrong)} record analysed as a value that is not a boolean"
        )
    if not any(isinstance(value, bool) for value in flags.values()):
        return Languages(document=document, by_extension=by_extension, analysed=ANALYSED_LANGUAGES)
    # A language that records no flag while others do is refused, so the file cannot narrow or widen what is
    # analysed by leaving a language out of the flags rather than by saying what it wants.
    silent = sorted(name for name, value in flags.items() if value is None)
    if silent:
        raise LanguagesUnavailable(
            f"{where}: {', '.join(silent)} record no analysed flag while other languages do"
        )
    return Languages(document=document, by_extension=by_extension,
                     analysed=frozenset(name for name, value in flags.items() if value is True))


@lru_cache(maxsize=8)
def _cached_languages(path: str, size: int, mtime_ns: int) -> Languages:  # size and mtime only key the memo
    return _read_languages(Path(path))


def languages(root: Path | None = None) -> Languages:
    """The language vocabulary for a tree, read once per file version."""
    path = (root or repo_root()) / LANGUAGES_FILE
    try:
        stat = path.stat()
    except OSError as exc:
        raise LanguagesUnavailable(f"{LANGUAGES_FILE.as_posix()}: {exc}") from exc
    return _cached_languages(str(path), stat.st_size, stat.st_mtime_ns)


def is_lockfile(path: str) -> bool:
    """A lockfile the engine knows, outside a directory that holds installed copies.

    The names and the directories come from ``catalog/ecosystems.json``: adding an ecosystem is an entry there, not a
    change to the vocabulary, and not to this function.
    """
    vocabulary = ecosystems()
    parts = PurePosixPath(path).parts
    return (bool(parts) and parts[-1] in vocabulary.supported
            and not vocabulary.dependency_dirs.intersection(parts[:-1]))


