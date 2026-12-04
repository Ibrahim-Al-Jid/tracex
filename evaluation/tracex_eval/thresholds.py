"""The hybrid-versus-baseline gates (R1.4). They bind only once the project owner has approved them in the file."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

PATH = Path(__file__).resolve().parents[1] / "datasets" / "express-config-corpus" / "thresholds.json"


class ThresholdsNotApproved(RuntimeError):
    pass


def load() -> dict[str, Any]:
    return json.loads(PATH.read_text(encoding="utf-8"))


def require_approved() -> dict[str, Any]:
    """Return the gates, or refuse: a hybrid run must not be scored against numbers nobody approved."""
    doc = load()
    if doc["status"] != "approved" or not doc.get("approved_by") or not doc.get("approved_on"):
        raise ThresholdsNotApproved("the thresholds are a proposal; the owner has not approved them")
    return doc
