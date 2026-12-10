"""Trivy: one observation per failing misconfiguration, with the file and the lines the check read."""

from __future__ import annotations

from typing import Any

from tracex.deterministic.dispatch.failure import ToolFailure
from tracex.deterministic.dispatch.normalizers.common import _strip_src
from tracex.deterministic.dispatch.normalizers.contract import Exclusion, ToolOutput


def _trivy(data: Any, tool: dict[str, Any]) -> ToolOutput:
    """One observation per failing misconfiguration, with the file and the lines the check read.

    Trivy's report carries the check id, a title, a severity and the cause metadata, and it can carry the lines it read.
    A finding needs the file, the check and the line: the lines themselves stay in the sandbox, because the point of the
    finding is that a person opens the file, not that the product republishes it. Only checks a capability ships map to
    a rule id; anything else keeps its own id and is dropped at the registry boundary, which is the existing rule for an
    unknown rule.
    """
    if not isinstance(data, dict):
        raise ToolFailure("tool_reported_unexpected_output", "trivy output is not an object", tool="trivy")
    observations: list[dict[str, Any]] = []
    passing = 0
    for result in data.get("Results") or []:
        if not isinstance(result, dict):
            raise ToolFailure("tool_reported_unexpected_output", "trivy result is not an object", tool="trivy")
        target = _strip_src(str(result.get("Target", "")))
        for found in result.get("Misconfigurations") or []:
            if not isinstance(found, dict):
                raise ToolFailure("tool_reported_unexpected_output", "trivy finding is not an object", tool="trivy")
            if found.get("Status") != "FAIL":
                # a check that passed is a result the tool evaluated and had nothing to report on. It is counted as an
                # exclusion rather than dropped, so the arithmetic below is about results and not about every check.
                passing += 1
                continue
            check = found.get("ID")
            if not isinstance(check, str) or not check or not target:
                raise ToolFailure("tool_reported_unexpected_output", "trivy finding has no check or target", tool="trivy")
            cause = found.get("CauseMetadata") or {}
            observations.append({
                "kind": "misconfiguration", "rule_id": (tool.get("check_ids") or {}).get(check, f"trivy.{check.lower()}"),
                "weakness_id": None,
                "locator": {"path": target, "start_line": cause.get("StartLine"), "end_line": cause.get("EndLine")},
                "identity": f"{target}|{check}|{cause.get('StartLine')}",
                "payload": {"check": check, "title": found.get("Title"), "severity": found.get("Severity")},
            })
    observations.sort(key=lambda o: (o["locator"]["path"], str(o["locator"]["start_line"]), o["rule_id"]))
    # Trivy lists the files it found something in, not the files it read, so the scanned list stays empty.
    return ToolOutput(observations=observations, scanned=[],
                      reported=len(observations) + passing,
                      exclusions=[Exclusion("check_passed", passing,
                                            "checks the tool evaluated and passed")] if passing else [])


