"""The Trivy misconfiguration concepts, and the register of check ids the pinned bundle carries (phase 5, step 1.3).

Two files, and the split is the point.

``catalog/advisories/trivy-checks/<version>.json`` is the register: every check the pinned Trivy bundle carries, with its
title, generated from the binary rather than typed, and carrying its own provenance - version, digest, date and the
command that produced it. ``catalog/trivy-concepts.json`` is written by a person: it says which concept exists, which
weakness and CWE it carries, which fixture line each kind is, and which of the register's ids implement it.

The refusal is what keeps a hand-typed id out of the catalogue: an id the register does not hold is an error, a concept
with no id is an error, and a register that is missing, empty, of another Trivy version, or without provenance is an
error rather than a pass with nothing to compare against. A register that cannot be verified does not load, which is the
same rule the language vocabulary and the licence register follow.

``render_register`` is the one place the register's bytes are decided. Regenerating the same checks at the same version
therefore produces the same file, byte for byte, and a hand edit to the committed file shows up as a difference instead
of passing unnoticed.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

CONCEPTS_FILE = Path("catalog") / "trivy-concepts.json"
REGISTER_DIR = Path("catalog") / "advisories" / "trivy-checks"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
#: The four lines every concept carries: one that must fire, one that must stay clean, one that fires before the fix and
#: stops after it, and one that is close to the pattern and must stay clean.
FIXTURE_KINDS = ("positive", "clean", "fixed", "near_miss")


class TrivyChecksUnavailable(RuntimeError):
    """The concept map, or the register it is checked against, is missing or unusable."""


@dataclass(frozen=True)
class Check:
    id: str
    title: str


@dataclass(frozen=True)
class Concept:
    concept: str
    weakness_id: str
    cwe: str
    format: str
    checks: tuple[str, ...]


@dataclass(frozen=True)
class Register:
    version: str
    digest: str
    generated: str
    produced_by: str
    checks: dict[str, Check]

    def holds(self, check_id: str) -> bool:
        return check_id in self.checks


@dataclass(frozen=True)
class Concepts:
    tool_id: str
    tool_version: str
    concepts: dict[str, Concept]


def register_path(version: str) -> Path:
    return REGISTER_DIR / f"{version}.json"


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def render_register(version: str, digest: str, generated: str, produced_by: str, checks: Iterable[Check]) -> str:
    """The register's bytes: one fixed key order, ids sorted, two-space indent, one trailing newline."""
    document = {
        "tool": "trivy",
        "version": version,
        "digest": digest,
        "generated": generated,
        "produced_by": produced_by,
        "scope": "Every misconfiguration check the pinned Trivy bundle carries, deprecated ones included.",
        "check_count": len(list(checks)) if isinstance(checks, list) else None,
        "checks": [{"id": c.id, "title": c.title} for c in sorted(checks, key=lambda c: c.id)],
    }
    document["check_count"] = len(document["checks"])
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def read_register(root: Path, version: str) -> Register:
    """The register at the pinned version, or a refusal: a register that cannot be verified does not load."""
    path = root / register_path(version)
    where = register_path(version).as_posix()
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise TrivyChecksUnavailable(
            f"{where}: the pinned bundle's register is missing ({exc}); it is generated from the pinned trivy binary, "
            f"so no check id can be verified until it exists") from exc
    except ValueError as exc:
        raise TrivyChecksUnavailable(f"{where}: not valid JSON: {exc}") from exc
    if not isinstance(document, dict):
        raise TrivyChecksUnavailable(f"{where}: the top level is not an object")
    if document.get("tool") != "trivy":
        raise TrivyChecksUnavailable(f"{where}: tool is {document.get('tool')!r}, not 'trivy'")
    if document.get("version") != version:
        raise TrivyChecksUnavailable(
            f"{where}: the register was generated from trivy {document.get('version')!r}, not {version!r}")
    digest = document.get("digest")
    if not isinstance(digest, str) or not SHA256_RE.match(digest):
        raise TrivyChecksUnavailable(f"{where}: digest is {digest!r}, not the sha256 of the pinned trivy release")
    generated = document.get("generated")
    if not isinstance(generated, str) or not DATE_RE.match(generated):
        raise TrivyChecksUnavailable(f"{where}: generated is {generated!r}, not a YYYY-MM-DD date")
    if not _text(document.get("produced_by")):
        raise TrivyChecksUnavailable(f"{where}: produced_by is missing, so the register's provenance is unknown")
    entries = document.get("checks")
    if not isinstance(entries, list) or not entries:
        raise TrivyChecksUnavailable(f"{where}: the register holds no check ids, so nothing can be verified against it")
    checks: dict[str, Check] = {}
    for entry in entries:
        if not isinstance(entry, dict) or not _text(entry.get("id")) or not _text(entry.get("title")):
            raise TrivyChecksUnavailable(f"{where}: a check entry is not an object with an id and a title: {entry!r}")
        check_id = str(entry["id"])
        if check_id in checks:
            raise TrivyChecksUnavailable(f"{where}: {check_id} is listed twice")
        checks[check_id] = Check(check_id, str(entry["title"]))
    if document.get("check_count") != len(checks):
        raise TrivyChecksUnavailable(
            f"{where}: check_count is {document.get('check_count')!r} and the register lists {len(checks)}")
    return Register(version, digest, generated, str(document["produced_by"]), checks)


def read_concepts(root: Path) -> Concepts:
    """The concept map, or a refusal: every id it names has to be one the register holds."""
    path = root / CONCEPTS_FILE
    where = CONCEPTS_FILE.as_posix()
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise TrivyChecksUnavailable(f"{where}: {exc}") from exc
    except ValueError as exc:
        raise TrivyChecksUnavailable(f"{where}: not valid JSON: {exc}") from exc
    if not isinstance(document, dict):
        raise TrivyChecksUnavailable(f"{where}: the top level is not an object")
    for field in ("tool_id", "tool_version"):
        if not _text(document.get(field)):
            raise TrivyChecksUnavailable(f"{where}: {field} is missing")
    entries = document.get("concepts")
    if not isinstance(entries, list) or not entries:
        raise TrivyChecksUnavailable(f"{where}: concepts is missing or empty")
    register = read_register(root, str(document["tool_version"]))
    concepts: dict[str, Concept] = {}
    errors: list[str] = []
    for entry in entries:
        if not isinstance(entry, dict):
            errors.append(f"{where}: a concept that is not an object")
            continue
        for field in ("concept", "weakness_id", "cwe", "format"):
            if not _text(entry.get(field)):
                errors.append(f"{where}: a concept is missing {field}")
        fixtures = entry.get("fixtures")
        if not isinstance(fixtures, dict) or set(fixtures) != set(FIXTURE_KINDS):
            errors.append(f"{where}: {entry.get('concept', 'a concept')} does not carry the four fixture lines "
                          f"{', '.join(sorted(FIXTURE_KINDS))}")
        checks = entry.get("checks")
        name = str(entry.get("concept", "a concept"))
        if not isinstance(checks, list) or not checks:
            errors.append(f"{name}: ships no check id, so the concept is a label with nothing behind it")
            continue
        unknown = sorted(str(c) for c in checks if not register.holds(str(c)))
        if unknown:
            errors.append(f"{name}: {', '.join(unknown)} is not a check id the {register.version} register holds")
            continue
        if name in concepts:
            errors.append(f"{name}: listed twice")
            continue
        concepts[name] = Concept(name, str(entry["weakness_id"]), str(entry["cwe"]), str(entry["format"]),
                                 tuple(str(c) for c in checks))
    if errors:
        raise TrivyChecksUnavailable("; ".join(errors))
    return Concepts(str(document["tool_id"]), str(document["tool_version"]), concepts)
