"""Semgrep: one observation per rule match, plus the files it says it scanned."""

from __future__ import annotations

from typing import Any

from tracex.deterministic.dispatch.normalizers.common import _strip_src
from tracex.deterministic.dispatch.normalizers.contract import ToolOutput


def _semgrep(data: dict[str, Any], tool: dict[str, Any]) -> ToolOutput:
    results = data.get("results", [])
    return ToolOutput(observations=[_normalize_semgrep(r) for r in results],
                      scanned=[_strip_src(p) for p in data.get("paths", {}).get("scanned", [])],
                      reported=len(results))


def _normalize_semgrep(result: dict[str, Any]) -> dict[str, Any]:
    check_id = result["check_id"]
    rule_id = check_id[check_id.index("tracex."):] if "tracex." in check_id else check_id
    path = result["path"]
    if path.startswith("/work/src/"):
        path = path[len("/work/src/"):]
    return {
        "kind": "rule_match",
        "rule_id": rule_id,
        "weakness_id": result.get("extra", {}).get("metadata", {}).get("weakness_id"),
        "locator": {"path": path, "start_line": result["start"]["line"], "end_line": result["end"]["line"]},
    }
