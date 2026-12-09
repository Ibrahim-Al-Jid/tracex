"""The languages TraceX reads, as data: the extensions each one owns and which of them the scanner analyses.

One file for the scanner side of the language vocabulary, ``catalog/languages.json``, the same file
``intelligence/models/scope.py`` reads for the model side. Two flags answer two different questions and neither
implies the other: ``model_visible`` says whether a model request may contain a language, ``analysed`` says whether a
file in that language is planned into a scan. A language can be read, inventoried and handed to the deterministic
tools without being analysed as source (json today), and a language can be analysed without being sent to a model.

A missing or malformed file stops the service instead of falling back to a list in Python, the way the ecosystem
vocabulary does: a list in code is what this replaces, so a fallback would keep it alive. The one exception is a file
that records no ``analysed`` flag at all, which is the vocabulary having landed before the flag: that keeps the
built-in set below, because it is a real state of the file and the safe direction is to analyse what was analysed
before rather than to stop scanning.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Final

from tracex.core.limits import repo_root

LANGUAGES_FILE = Path("catalog") / "languages.json"

#: The languages the scanner analysed before the vocabulary recorded the flag. A file that records no ``analysed``
#: flag at all keeps this set, so the vocabulary landing before the flag cannot change what is scanned.
ANALYSED_LANGUAGES: Final = frozenset({"javascript", "typescript", "python"})


class LanguagesUnavailable(RuntimeError):
    """``catalog/languages.json`` is missing or wrong. The service does not start on a vocabulary it could not read."""


@dataclass(frozen=True)
class Languages:
    """The language vocabulary for one tree, as the scanner reads it."""

    document: dict[str, Any]
    by_extension: dict[str, str]  # ".tsx" -> "typescript"
    analysed: frozenset[str]  # the languages a snapshot file is analysed in

    @property
    def declared(self) -> tuple[str, ...]:
        """Every language the vocabulary names, in the order the file lists them."""
        return tuple(self.document["languages"])


def _extensions(name: str, record: dict[str, Any], where: str) -> tuple[str, ...]:
    listed = record.get("extensions")
    if not isinstance(listed, list) or not listed:
        raise LanguagesUnavailable(f"{where}: {name} lists no extensions")
    out: list[str] = []
    for item in listed:
        if not isinstance(item, str) or not item.startswith(".") or len(item) < 2:
            raise LanguagesUnavailable(f"{where}: {name} has an extension {item!r} that is not a dotted suffix")
        out.append(item.lower())
    return tuple(out)


def _read(path: Path) -> Languages:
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
def _cached(path: str, size: int, mtime_ns: int) -> Languages:  # size and mtime only key the memo
    return _read(Path(path))


def languages(root: Path | None = None) -> Languages:
    """The language vocabulary for a tree, read once per file version."""
    path = (root or repo_root()) / LANGUAGES_FILE
    try:
        stat = path.stat()
    except OSError as exc:
        raise LanguagesUnavailable(f"{LANGUAGES_FILE.as_posix()}: {exc}") from exc
    return _cached(str(path), stat.st_size, stat.st_mtime_ns)
