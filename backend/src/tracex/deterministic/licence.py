"""The licence register: one row per rule file, and the data line the report must show for its family (step 1.2).

A rule file ships to users, so the licence it arrives under has to be readable next to it rather than reconstructed from
a tool definition. ``catalog/licence.json`` is that register, keyed by the rule file's path in the repository.

Three refusals, and they are the point of the file: a rule file with no row, a row whose ``licence`` is ``unknown``
while ``ships`` is true, and a row whose ``family`` is ``copyleft`` while ``ships`` is true. The first stops a rule
arriving without its licence being read; the other two stop a rule shipping under terms the catalogue does not accept.

``first_party`` is the family for the rules this project writes: there is no third-party licence to read and no
attribution to carry, and calling such a rule ``permissive`` would describe terms nobody granted. It is the one family
the sheet that specified this step did not name, because the sheet was written for rules taken from elsewhere, and it is
guarded: a first_party row has to name this repository (``.``) as its source, so a rule copied from somewhere else
cannot claim the family.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from tracex.deterministic.catalog import CONFIG_NAMES, CONFIG_SUFFIXES, RULE_SUFFIXES, engine_root

LICENCE_FILE = "licence.json"

#: The families a row may name. ``first_party`` is this project's own rules; ``unknown`` is a licence nobody has read.
FAMILIES = ("permissive", "weak_copyleft", "copyleft", "public_domain", "unknown", "first_party")

#: The only source a first_party row may name: the repository root, as a path in the tree. A rule copied from elsewhere
#: keeps its real source and its real licence, so the family cannot be claimed by writing first_party next to a URL.
FIRST_PARTY_SOURCE = "."

REQUIRED_FIELDS = ("rule_file", "source", "source_url", "licence", "family", "modified", "ships", "notice",
                   "reviewed_by", "reviewed_at")


class LicenceError(RuntimeError):
    """``catalog/licence.json`` is missing or unreadable. The registry does not start on a register it could not read."""


@dataclass(frozen=True)
class Row:
    rule_file: str
    source: str
    source_url: str
    licence: str
    family: str
    modified: bool
    ships: bool
    notice: str | None
    reviewed_by: str
    reviewed_at: str


def rule_files(root: Path) -> tuple[str, ...]:
    """Every rule or config file a check folder owns, as a path relative to the repository root."""
    checks = engine_root(root) / "checks"
    if not checks.is_dir():
        return ()
    found = []
    for check in sorted(p for p in checks.iterdir() if p.is_dir()):
        rules = check / "rules"
        if not rules.is_dir():
            continue
        for path in sorted(p for p in rules.iterdir() if p.is_file()):
            if path.suffix in RULE_SUFFIXES + CONFIG_SUFFIXES or path.name in CONFIG_NAMES:
                found.append(path.relative_to(root).as_posix())
    return tuple(found)


def _row(entry: object, where: str, errors: list[str]) -> Row | None:
    if not isinstance(entry, dict):
        errors.append(f"{where}: a row that is not an object")
        return None
    missing = [name for name in REQUIRED_FIELDS if name not in entry]
    if missing:
        errors.append(f"{where}: {entry.get('rule_file', 'a row')} is missing {', '.join(missing)}")
        return None
    for name in ("rule_file", "source", "source_url", "licence", "family", "reviewed_by", "reviewed_at"):
        if not isinstance(entry[name], str) or not entry[name].strip():
            errors.append(f"{where}: {entry['rule_file']} has an empty {name}")
            return None
    for name in ("modified", "ships"):
        if not isinstance(entry[name], bool):
            errors.append(f"{where}: {entry['rule_file']} records {name} as a value that is not a boolean")
            return None
    notice = entry["notice"]
    if notice is not None and not isinstance(notice, str):
        errors.append(f"{where}: {entry['rule_file']} records a notice that is not text")
        return None
    if entry["family"] not in FAMILIES:
        errors.append(f"{where}: {entry['rule_file']} names family {entry['family']!r}, which is not one of "
                      f"{', '.join(FAMILIES)}")
        return None
    # The two refusals the register exists for: terms the catalogue does not accept, and a licence nobody read.
    if entry["ships"] and entry["family"] == "copyleft":
        errors.append(f"{where}: {entry['rule_file']} ships under {entry['licence']}, whose family is copyleft")
    if entry["ships"] and entry["licence"].strip().lower() == "unknown":
        errors.append(f"{where}: {entry['rule_file']} ships with licence unknown")
    if entry["family"] == "first_party" and entry["source"].strip() != FIRST_PARTY_SOURCE:
        errors.append(f"{where}: {entry['rule_file']} is first_party and names source {entry['source']!r}, "
                      f"which is not this repository ({FIRST_PARTY_SOURCE!r})")
    return Row(**{name: entry[name] for name in REQUIRED_FIELDS})


def read_register(root: Path) -> tuple[dict[str, Row], list[str]]:
    """The register's rows by rule file path, and every reason it is not usable as it stands."""
    errors: list[str] = []
    path = engine_root(root) / LICENCE_FILE
    where = f"catalog/{LICENCE_FILE}"
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        return {}, [f"{where}: {exc}"]
    except ValueError as exc:
        return {}, [f"{where}: not valid JSON: {exc}"]
    entries = document.get("rules") if isinstance(document, dict) else None
    if not isinstance(entries, list):
        return {}, [f"{where}: rules is missing or not a list"]
    rows: dict[str, Row] = {}
    for entry in entries:
        row = _row(entry, where, errors)
        if row is None:
            continue
        if row.rule_file in rows:
            errors.append(f"{where}: {row.rule_file} is listed twice")
            continue
        rows[row.rule_file] = row
    on_disk = set(rule_files(root))
    for missing in sorted(on_disk - set(rows)):
        errors.append(f"{where}: {missing} is a rule file with no licence row")
    for dangling in sorted(set(rows) - on_disk):
        errors.append(f"{where}: {dangling} has a licence row and is not a rule file in the tree")
    return rows, errors


def load_register(root: Path) -> dict[str, Row]:
    """The register, or a refusal: a tree whose register cannot be read does not start."""
    rows, errors = read_register(root)
    if errors:
        raise LicenceError("; ".join(errors))
    return rows


def data_line(row: Row) -> str | None:
    """The attribution line the report carries for this rule file's family, or None when there is nothing to say."""
    if not row.ships:
        return None
    if row.family == "permissive":
        line = f"Rules from {row.source}, {row.licence}."
        return f"{line} {row.notice}" if row.notice else line
    if row.family == "weak_copyleft":
        state = "modified" if row.modified else "unmodified"
        return f"Rules from {row.source}, {row.licence}; the rule text is {state}."
    if row.family == "public_domain":
        return f"Rules from {row.source}, public domain."
    # first_party carries no obligation, copyleft never ships and unknown is refused above, so none of them has a line.
    return None


def attribution_lines(root: Path) -> tuple[str, ...]:
    """Every data line the report must show, once each and in a stable order."""
    rows = load_register(root)
    lines = {line for line in (data_line(row) for row in rows.values()) if line}
    return tuple(sorted(lines))
