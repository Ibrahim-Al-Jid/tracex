"""Dockerfile checks: one observation per instruction the reader reported, plus the files it read."""

from __future__ import annotations

from typing import Any

from tracex.deterministic.dispatch.failure import ToolFailure
from tracex.deterministic.dispatch.normalizers.common import _strip_src
from tracex.deterministic.dispatch.normalizers.contract import ToolOutput


def _dockerfile_checks(data: Any, tool: dict[str, Any]) -> ToolOutput:
    """One observation per instruction the reader reported, at the line the instruction starts on.

    The checker reports ``{results: [{check_id, path, start, end}], scanned: [paths], parse_errors: [paths]}``, the same
    shape internal-checks and the flow checks report, and the same reading applies: a result carries the rule it matched
    and the span a reader opens, and the file's content stays in the sandbox. ``parse_errors`` names files the reader
    could not parse and is not a result, so it is not counted here, exactly as it is not for internal-checks.

    ``reported`` is the tool's own result count, so a result this adapter failed to turn into an observation is a
    broken accounting rather than a quiet drop.
    """
    if not isinstance(data, dict):
        raise ToolFailure("tool_reported_unexpected_output", "dockerfile-checks output is not an object",
                          tool="dockerfile-checks")
    results = data.get("results")
    if not isinstance(results, list):
        raise ToolFailure("tool_reported_unexpected_output", "dockerfile-checks output carries no results list",
                          tool="dockerfile-checks")
    observations: list[dict[str, Any]] = []
    for result in results:
        if not isinstance(result, dict):
            raise ToolFailure("tool_reported_unexpected_output", "a dockerfile-checks result is not an object",
                              tool="dockerfile-checks")
        check, path = result.get("check_id"), result.get("path")
        if not isinstance(check, str) or not check or not isinstance(path, str) or not path:
            raise ToolFailure("tool_reported_unexpected_output",
                              "a dockerfile-checks result carries no rule id or no path", tool="dockerfile-checks")
        locator: dict[str, Any] = {"path": _strip_src(path)}
        start, end = result.get("start"), result.get("end")
        if isinstance(start, int) and isinstance(end, int):
            locator["start_line"], locator["end_line"] = start, end
        observations.append({"kind": "rule_match", "rule_id": check, "weakness_id": None, "locator": locator})
    observations.sort(key=lambda o: (o["locator"]["path"], o["locator"].get("start_line", 0), o["rule_id"]))
    return ToolOutput(observations=observations, scanned=[_strip_src(str(p)) for p in data.get("scanned") or []],
                      reported=len(results))
