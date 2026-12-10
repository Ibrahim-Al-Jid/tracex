"""TraceX's own reviewed checks: one finding per check that matched, at the line it read.

``sandbox/checks/internal_checks.py`` writes ``{"results": [...], "scanned": [...], "parse_errors": [...]}``, and each
result is a check id, a path relative to the source root, and the lines it matched. The check id is the rule id here:
the catalogue defines one rule per check out of the same ``builtin_rules`` table, so the adapter carries the tool's own
id through rather than inventing one, and a check id no capability ships is dropped at the registry boundary with the
run saying how many it saw, exactly as a bundled Trivy check is.

A file the run could not parse is discarded with that reason, so a partial run states itself instead of reading as a
clean one. These checks are the only producer for ten of the thirty capabilities, and they never execute anything from
the scanned source.
"""

from __future__ import annotations

from tracex.deterministic.adapters.base import (
    Adapter,
    AdapterRefused,
    AdapterResult,
    Discarded,
    RunContext,
    build_finding,
    load_json,
)


class InternalChecksAdapter(Adapter):
    tool_id = "internal-checks"
    tool_version = "3"
    tested_versions = ("3",)
    cannot_express = (
        "a resolved dependency tree, because nothing is installed and no registry is reached",
        "a manifest format the checks do not read",
        "whether a matched line is reachable, which needs the code index the identity stage holds",
    )

    def convert(self, payload: bytes, context: RunContext) -> AdapterResult:
        data = load_json(payload, tool_id=self.tool_id)
        if not isinstance(data, dict):
            raise AdapterRefused("malformed", "internal checks output is not an object")
        findings, discarded = [], []
        received = 0
        for index, result in enumerate(data.get("results") or []):
            received += 1
            ref = f"results[{index}]"
            if not isinstance(result, dict):
                discarded.append(Discarded(ref, "result is not an object"))
                continue
            check, path = result.get("check_id"), result.get("path")
            if not isinstance(check, str) or not check or not isinstance(path, str) or not path:
                discarded.append(Discarded(ref, "no check id or no path, so the locator cannot resolve"))
                continue
            rule_id = check
            start = result.get("start") if isinstance(result.get("start"), int) else None
            end = result.get("end") if isinstance(result.get("end"), int) else None
            findings.append(build_finding(
                context,
                key=rule_id,
                weakness_id=self.weaknesses.get(rule_id),
                path=path,
                tool_id=self.tool_id,
                tool_version=self.tool_version,
                rule_id=rule_id,
                ruleset="internal-checks",
                raw_ref=ref,
                start_line=start,
                end_line=end,
            ))
        for index, path in enumerate(data.get("parse_errors") or []):
            received += 1
            discarded.append(Discarded(f"parse_errors[{index}]",
                                       f"{path} could not be parsed, so its checks did not run"))
        return AdapterResult(findings=tuple(findings), received=received, discarded=tuple(discarded),
                             scanned=tuple(data.get("scanned") or ()))
