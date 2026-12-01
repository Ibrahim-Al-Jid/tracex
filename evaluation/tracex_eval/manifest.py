"""Case manifest validation. Synthetic cases only: no customer code and no real secrets in this repository."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

REQUIRED = {"case_id", "source", "license", "synthetic", "expected"}


class ManifestError(ValueError):
    pass


def load_manifest(path: Path) -> dict[str, Any]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    missing = REQUIRED - doc.keys()
    if missing:
        raise ManifestError(f"{path.name}: missing {sorted(missing)}")
    if doc["synthetic"] is not True:
        raise ManifestError(f"{path.name}: only synthetic cases are allowed in this repository")
    for e in doc["expected"]:
        if not {"weakness_id", "path"} <= e.keys():
            raise ManifestError(f"{path.name}: expected item needs weakness_id and path")
    return doc
