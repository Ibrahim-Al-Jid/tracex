"""Trivy: one observation per failing misconfiguration, with the file and the lines the check read."""

from __future__ import annotations

from typing import Any

from tracex.deterministic.dispatch.failure import ToolFailure
from tracex.deterministic.dispatch.normalizers.common import _strip_src
from tracex.deterministic.dispatch.normalizers.contract import Exclusion, ToolOutput


def _trivy(data: Any, tool: dict[str, Any]) -> ToolOutput:
    """One observation per failing misconfiguration, with the file and, when the check read one, the line it read.

    Trivy's report carries the check id, a title, a severity and the cause metadata, and the cause metadata can carry
    the lines the check read. A finding needs the file and the check; the line is the span a reader opens, and a check
    that is not about one line reports none. The lines themselves stay in the sandbox, because the point of the
    finding is that a person opens the file, not that the product republishes it. Only checks a capability ships map to
    a rule id; anything else keeps its own id and is dropped at the registry boundary, which is the existing rule for an
    unknown rule.
    """
    if not isinstance(data, dict):
        raise ToolFailure("tool_reported_unexpected_output", "trivy output is not an object", tool="trivy")
    observations: list[dict[str, Any]] = []
    passing = 0
    seen: set[str] = set()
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
                if isinstance(found.get("ID"), str):
                    seen.add(found["ID"])
                continue
            check = found.get("ID")
            if not isinstance(check, str) or not check or not target:
                raise ToolFailure("tool_reported_unexpected_output", "trivy finding has no check or target", tool="trivy")
            seen.add(check)
            cause = found.get("CauseMetadata") or {}
            start, end = cause.get("StartLine"), cause.get("EndLine")
            # A check that is not about one line reports no cause lines at all: DS-0002, the image user is root, and
            # DS-0026, no HEALTHCHECK, carry neither StartLine nor EndLine. Such a finding is real and has no span, so
            # the locator carries the file and no line keys rather than a span whose ends are None: a span of None is
            # not a span, and every reader that treated it as one raised on int(None).
            locator: dict[str, Any] = {"path": target}
            if isinstance(start, int) and isinstance(end, int):
                locator["start_line"], locator["end_line"] = start, end
            rule_id = (tool.get("check_ids") or {}).get(check, f"trivy.{check.lower()}")
            observations.append({
                # The weakness is the one the tool record already declares for this rule. It used to be left None and
                # filled by nothing, which meant the E3 predicate could never bind an observation to the weakness it
                # belongs to: `_bound_span` asks the observation for the weakness it is evidence for, and a None there
                # is not a match for anything.
                "kind": "misconfiguration", "rule_id": rule_id,
                "weakness_id": (tool.get("builtin_rules") or {}).get(rule_id),
                "locator": locator,
                # The identity is the file the check failed on, not the check id or the line: both move when a rule is
                # renumbered or a line is added above, and either one turned the same misconfiguration into a second
                # finding (ERR-17).
                "identity": target,
                "payload": {"check": check, "title": found.get("Title"), "severity": found.get("Severity")},
            })
    observations.sort(key=lambda o: (o["locator"]["path"], str(o["locator"].get("start_line")), o["rule_id"]))
    # Trivy lists the files it found something in, not the files it read. None says exactly that, so coverage
    # records the check as executed without a file count instead of claiming the whole tree was read (ERR-01).
    return ToolOutput(observations=observations, scanned=None,
                      reported=len(observations) + passing,
                      exclusions=[Exclusion("check_passed", passing,
                                            "checks the tool evaluated and passed")] if passing else [],
                      checks_seen=frozenset(seen),
                      # Trivy lists the checks its findings could have come from, and the passes it evaluated on the
                      # resource types it found. It does not name every check it evaluated: a security-group check on a
                      # bucket-only tree is absent because there is nothing for it to read, not because it did not run.
                      # So absence from this report is not evidence either way, and this tool does not claim
                      # exhaustiveness (ERR-14). Anything reading `checks_seen` must treat a missing check as unknown -
                      # never as "did not run", and never as "ran".
                      reports_checks=False,
                      # It does name per-check verdicts: every check it evaluated on a resource type it found is
                      # in the report, passing or failing. What it does not claim is exhaustiveness over the
                      # whole catalogue, which is the field above. So a run that names no check at all has said
                      # nothing about every registered check, and coverage reads that as unknown.
                      names_verdicts=True)


