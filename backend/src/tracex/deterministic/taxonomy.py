"""The taxonomies the weakness records point into, as data instead of a table in prose.

A weakness record says which CWE it is. Nothing used to say what that CWE is called, whether it is still current, or
whether it sits in the published Top 25, so a reader had to leave the repository to find out and a report had no way to
carry the answer. The files in ``catalog/taxonomies/`` hold the published lists - CWE, the CWE Top 25 for 2025, OWASP
Top 10:2025, the OWASP API Security Top 10 for 2023 and ASVS 5.0.0 - each with the address it came from and the day it
was read.

The join is through CWE: a weakness names one, the file holds its published name and status, and the Top 25 file says
whether it is ranked. The registry refuses a weakness that names a CWE these files do not hold, and refuses a tree that
carries no readable taxonomy at all (detection catalogue, step 0.5), because a reference nothing can resolve is the same defect as a
dangling capability reference.

The OWASP and ASVS files stop at category and chapter level on purpose. Both editions publish their categories, and the
2025 Top 10 publishes no complete category-to-CWE mapping, so this module does not invent one: a category is cited by a
person who has read it, and the file's job is to make sure the identifier they cite is one that exists.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from tracex.core.limits import repo_root

TAXONOMY_DIR = Path("catalog") / "taxonomies"
CWE_FILE = TAXONOMY_DIR / "cwe.json"
TOP25_FILE = TAXONOMY_DIR / "cwe-top25-2025.json"
#: Every taxonomy file the matrix joins through, so a reader of the page and the loader name the same set.
TAXONOMY_FILES = (
    CWE_FILE,
    TOP25_FILE,
    TAXONOMY_DIR / "owasp-top10-2025.json",
    TAXONOMY_DIR / "owasp-api-2023.json",
    TAXONOMY_DIR / "asvs-5.0.0.json",
)
CWE_ID_RE = re.compile(r"^CWE-\d+$")
#: What MITRE's vulnerability mapping status can say about a CWE. ``discouraged`` means the entry must not be used to map
#: a real weakness; ``limited`` means it may be, in the situations the entry names.
MAPPING_VALUES = ("discouraged", "limited")


class TaxonomyUnavailable(RuntimeError):
    """A taxonomy file is missing or wrong. The registry does not start on a taxonomy it could not read."""


@dataclass(frozen=True)
class Taxonomies:
    #: CWE id -> the published entry, as read from ``cwe.json``.
    cwe: dict[str, dict[str, Any]]
    #: CWE id -> its rank in the published Top 25, for the ones that are ranked.
    top25: dict[str, int]

    def is_known_cwe(self, cwe_id: str) -> bool:
        return cwe_id in self.cwe

    def name_of(self, cwe_id: str) -> str | None:
        entry = self.cwe.get(cwe_id)
        return entry["name"] if entry else None

    def mapping_of(self, cwe_id: str) -> str | None:
        """MITRE's vulnerability mapping status for the entry, when the entry carries one."""
        entry = self.cwe.get(cwe_id)
        return entry.get("vulnerability_mapping") if entry else None

    def top25_rank(self, cwe_id: str) -> int | None:
        return self.top25.get(cwe_id)


def _read(path: Path) -> dict[str, Any]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise TaxonomyUnavailable(f"{path}: {exc}") from exc
    if not isinstance(document, dict):
        raise TaxonomyUnavailable(f"{path}: not an object")
    return document


def _entries(path: Path) -> list[dict[str, Any]]:
    entries = _read(path).get("entries")
    if not isinstance(entries, list) or not entries:
        raise TaxonomyUnavailable(f"{path}: no entries")
    return [entry for entry in entries if isinstance(entry, dict)]


@lru_cache(maxsize=4)
def taxonomies(root: Path | None = None) -> Taxonomies:
    """The taxonomies under ``root``, read once per tree."""
    root = root or repo_root()
    cwe_path = root / CWE_FILE
    cwe: dict[str, dict[str, Any]] = {}
    for entry in _entries(cwe_path):
        cwe_id = entry.get("id")
        if not isinstance(cwe_id, str) or not CWE_ID_RE.match(cwe_id):
            raise TaxonomyUnavailable(f"{cwe_path}: {cwe_id!r} is not a CWE id")
        if cwe_id in cwe:
            raise TaxonomyUnavailable(f"{cwe_path}: {cwe_id} is listed twice")
        name = entry.get("name")
        if not isinstance(name, str) or not name:
            raise TaxonomyUnavailable(f"{cwe_path}: {cwe_id} has no name")
        mapping = entry.get("vulnerability_mapping")
        if mapping is not None and mapping not in MAPPING_VALUES:
            raise TaxonomyUnavailable(
                f"{cwe_path}: {cwe_id} has vulnerability_mapping {mapping!r}, not one of {', '.join(MAPPING_VALUES)}")
        cwe[cwe_id] = entry
    top_path = root / TOP25_FILE
    top25: dict[str, int] = {}
    for entry in _entries(top_path):
        cwe_id, rank = entry.get("id"), entry.get("rank")
        if not isinstance(cwe_id, str) or cwe_id not in cwe:
            raise TaxonomyUnavailable(f"{top_path}: {cwe_id!r} is not in {CWE_FILE}")
        if not isinstance(rank, int) or isinstance(rank, bool) or rank < 1:
            raise TaxonomyUnavailable(f"{top_path}: {cwe_id} has no rank")
        if cwe_id in top25:
            raise TaxonomyUnavailable(f"{top_path}: {cwe_id} is ranked twice")
        top25[cwe_id] = rank
    ranks = sorted(top25.values())
    if ranks != list(range(1, len(ranks) + 1)):
        raise TaxonomyUnavailable(f"{top_path}: ranks are not 1..{len(ranks)}")
    return Taxonomies(cwe=cwe, top25=top25)
