"""Internal checks: one observation per check that matched, plus the files the runner says it read."""

from __future__ import annotations

from typing import Any


def _internal(data: dict[str, Any], tool: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    observations = [{"kind": "rule_match", "rule_id": r["check_id"], "weakness_id": None,
                     "locator": {"path": r["path"], "start_line": r["start"], "end_line": r["end"]}}
                    for r in data.get("results", [])]
    return observations, list(data.get("scanned", []))
