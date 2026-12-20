"""Internal checks: one observation per check that matched, plus the files the runner says it read."""

from __future__ import annotations

from typing import Any

from tracex.deterministic.dispatch.normalizers.contract import ToolOutput


def _internal(data: dict[str, Any], tool: dict[str, Any]) -> ToolOutput:
    results = data.get("results", [])
    observations = [{"kind": "rule_match", "rule_id": r["check_id"], "weakness_id": None,
                     "locator": {"path": r["path"], "start_line": r["start"], "end_line": r["end"]}}
                    for r in results]
    return ToolOutput(observations=observations, scanned=list(data.get("scanned", [])), reported=len(results))
