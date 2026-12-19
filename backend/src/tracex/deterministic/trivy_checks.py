"""The Trivy concept map, and the register of the checks the pinned binary carries (detection catalogue, step 1.3).

Two files, and the split is the point.

``catalog/advisories/trivy-checks/<version>.json`` is the register: every check embedded in the pinned Trivy binary, read
out of the binary itself by ``tools/extract_trivy_checks.py``, with the binary's identity in its header. It is generated
and never hand-edited. ``catalog/trivy-concepts.json`` is written by a person: it names each concept, its weakness, its
CWE, what it sees and the four fixture lines, and it names the check ids that implement it.

The refusal is what keeps a hand-typed id out of the catalogue. An id the register does not hold is an error, a concept
with no id is an error, a concept without all four fixture lines is an error, and a register that is missing, empty, of
another version, without the binary's identity or with a count that disagrees with its rows is an error rather than a
pass with nothing to compare against. A register that cannot be verified does not load, which is the same rule the
language vocabulary and the licence register follow.
"""

from __future__ import annotations

import collections
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CONCEPTS_FILE = Path("catalog") / "trivy-concepts.json"
REGISTER_DIR = Path("catalog") / "advisories" / "trivy-checks"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
REVISION_RE = re.compile(r"^[0-9a-f]{7,64}$")
#: The four lines every concept carries: one that must fire, one that must stay clean, one that fires before the fix and
#: stops after it, and one that is close to the pattern and must stay clean.
FIXTURE_KINDS = ("positive", "clean", "fixed", "near_miss")
#: The header keys the generator writes, in its order. ``vcs_time`` is the commit timestamp the VCS recorded at build
#: time, not the moment of compilation.
HEADER_ORDER = ("tool", "version", "sha256", "size_bytes", "vcs_time", "vcs_revision", "vcs_modified", "goos",
                "goarch", "checks_source", "extracted_at_utc", "count", "count_by_severity", "count_by_category",
                "deprecated_count", "fields")
CHECK_ORDER = ("id", "avd_id", "slug", "title", "severity", "category", "provider", "namespace", "deprecated",
               "input_types")


class TrivyChecksUnavailable(RuntimeError):
    """The concept map, or the register it is checked against, is missing or unusable."""


@dataclass(frozen=True)
class Check:
    id: str
    title: str
    severity: str
    deprecated: bool
    input_types: tuple[str, ...]


@dataclass(frozen=True)
class Concept:
    concept: str
    weakness_id: str
    cwe: str
    checks: tuple[str, ...]


@dataclass(frozen=True)
class Register:
    version: str
    sha256: str
    size_bytes: int
    vcs_revision: str
    vcs_time: str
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


def render_register(document: dict[str, Any]) -> str:
    """The register's bytes: the header in one order, the rows sorted by id, the counts recomputed, one indent width.

    Regenerating the same binary therefore gives the same file, and a hand edit to the committed file shows up as a
    difference instead of passing unnoticed. ``tools/extract_trivy_checks.py`` renders the same document the same way,
    and a test holds the two together.
    """
    header = document["header"]
    checks = sorted(document["checks"], key=lambda row: row["id"])
    out: dict[str, Any] = {}
    for key in HEADER_ORDER:
        if key == "count":
            out["count"] = len(checks)
        elif key == "count_by_severity":
            out["count_by_severity"] = dict(collections.Counter(r["severity"] for r in checks).most_common())
        elif key == "count_by_category":
            out["count_by_category"] = dict(collections.Counter(r["category"] for r in checks).most_common())
        elif key == "deprecated_count":
            out["deprecated_count"] = sum(1 for r in checks if r["deprecated"])
        elif key in header:
            out[key] = header[key]
    rows = [{key: row[key] for key in CHECK_ORDER if key in row} for row in checks]
    return json.dumps({"header": out, "checks": rows}, indent=1, ensure_ascii=False)


def read_register(root: Path, version: str) -> Register:
    """The register at the pinned version, or a refusal: a register that cannot be verified does not load."""
    path = root / register_path(version)
    where = register_path(version).as_posix()
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise TrivyChecksUnavailable(
            f"{where}: the pinned binary's register is missing ({exc}); it is generated by "
            f"tools/extract_trivy_checks.py, so no check id can be verified until it exists") from exc
    except ValueError as exc:
        raise TrivyChecksUnavailable(f"{where}: not valid JSON: {exc}") from exc
    if not isinstance(document, dict) or not isinstance(document.get("header"), dict):
        raise TrivyChecksUnavailable(f"{where}: the top level is not an object with a header")
    header = document["header"]
    if header.get("tool") != "trivy":
        raise TrivyChecksUnavailable(f"{where}: tool is {header.get('tool')!r}, not 'trivy'")
    if not _text(header.get("version")):
        raise TrivyChecksUnavailable(f"{where}: version is {header.get('version')!r}, so the register names no binary")
    if header["version"] != version:
        raise TrivyChecksUnavailable(
            f"{where}: the register was generated from trivy {header['version']!r}, not {version!r}")
    sha = header.get("sha256")
    if not isinstance(sha, str) or not SHA256_RE.match(sha):
        raise TrivyChecksUnavailable(f"{where}: sha256 is {sha!r}, not the digest of the pinned binary")
    size = header.get("size_bytes")
    if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
        raise TrivyChecksUnavailable(f"{where}: size_bytes is {size!r}, not a byte count")
    revision = header.get("vcs_revision")
    if not isinstance(revision, str) or not REVISION_RE.match(revision):
        raise TrivyChecksUnavailable(f"{where}: vcs_revision is {revision!r}, not the commit the binary was built from")
    if not _text(header.get("vcs_time")):
        raise TrivyChecksUnavailable(f"{where}: vcs_time is missing, so the binary's build has no recorded date")
    if not _text(header.get("checks_source")):
        raise TrivyChecksUnavailable(f"{where}: checks_source is missing, so where the checks came from is unknown")
    rows = document.get("checks")
    if not isinstance(rows, list) or not rows:
        raise TrivyChecksUnavailable(f"{where}: the register holds no checks, so nothing can be verified against it")
    checks: dict[str, Check] = {}
    for row in rows:
        if not isinstance(row, dict) or not _text(row.get("id")) or not _text(row.get("title")):
            raise TrivyChecksUnavailable(f"{where}: a check row is not an object with an id and a title: {row!r}")
        check_id = str(row["id"])
        if check_id in checks:
            raise TrivyChecksUnavailable(f"{where}: {check_id} is listed twice")
        types = row.get("input_types") or []
        checks[check_id] = Check(check_id, str(row["title"]), str(row.get("severity")),
                                 bool(row.get("deprecated")), tuple(str(t) for t in types))
    if header.get("count") != len(checks):
        raise TrivyChecksUnavailable(f"{where}: count is {header.get('count')!r} and the register lists {len(checks)}")
    deprecated = sum(1 for check in checks.values() if check.deprecated)
    if header.get("deprecated_count") != deprecated:
        raise TrivyChecksUnavailable(
            f"{where}: deprecated_count is {header.get('deprecated_count')!r} and {deprecated} rows say deprecated")
    return Register(version, sha, size, revision, str(header["vcs_time"]), checks)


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
        name = str(entry.get("concept", "a concept"))
        for field in ("concept", "weakness_id", "cwe"):
            if not _text(entry.get(field)):
                errors.append(f"{where}: a concept is missing {field}")
        fixtures = entry.get("fixtures")
        if not isinstance(fixtures, dict) or set(fixtures) != set(FIXTURE_KINDS):
            errors.append(f"{where}: {name} does not carry the four fixture lines "
                          f"{', '.join(sorted(FIXTURE_KINDS))}")
        checks = entry.get("checks")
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
        concepts[name] = Concept(name, str(entry["weakness_id"]), str(entry["cwe"]),
                                 tuple(str(c) for c in checks))
    if errors:
        raise TrivyChecksUnavailable("; ".join(errors))
    return Concepts(str(document["tool_id"]), str(document["tool_version"]), concepts)
