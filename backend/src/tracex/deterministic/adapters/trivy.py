"""Trivy with its misconfiguration scanner on: one finding per failing check, at the lines the check read.

Trivy's report carries a check id, a title, a severity and the cause metadata. Only a check a capability ships has a
rule id the registry knows, so the adapter is given the catalogue's own check-to-rule map rather than inventing one:
``catalog/tools/trivy.json`` holds it, and a check with no entry keeps its own id and is dropped at the registry
boundary, which is the existing rule for an unregistered check.
"""

from __future__ import annotations

from collections.abc import Mapping

from tracex.deterministic.adapters.base import (
    Adapter,
    AdapterRefused,
    AdapterResult,
    Discarded,
    RunContext,
    build_finding,
    load_json,
)


class TrivyAdapter(Adapter):
    tool_id = "trivy"
    tool_version = "0.77.0"
    tested_versions = ("0.77.0",)
    cannot_express = (
        "whether the deployment actually exposes what the configuration suggests",
        "the vulnerability scanner's findings, which need a database the sandbox has no network to fetch",
        "an IaC framework whose checks the pinned binary does not bundle",
    )

    def __init__(self, check_ids: Mapping[str, str] | None = None) -> None:
        #: The catalogue's check-to-rule map, from the tool definition. Empty means every check keeps its own id.
        self.check_ids: Mapping[str, str] = dict(check_ids or {})

    def convert(self, payload: bytes, context: RunContext) -> AdapterResult:
        data = load_json(payload, tool_id=self.tool_id)
        if not isinstance(data, dict):
            raise AdapterRefused("malformed", "trivy output is not an object")
        findings, discarded = [], []
        received = 0
        for result_index, result in enumerate(data.get("Results") or []):
            if not isinstance(result, dict):
                continue
            target = _relative(str(result.get("Target") or ""))
            for found_index, found in enumerate(result.get("Misconfigurations") or []):
                ref = f"Results[{result_index}].Misconfigurations[{found_index}]"
                received += 1
                if not isinstance(found, dict):
                    discarded.append(Discarded(ref, "misconfiguration is not an object"))
                    continue
                if found.get("Status") != "FAIL":
                    discarded.append(Discarded(ref, f"status {found.get('Status')}, so nothing was found"))
                    continue
                check = found.get("ID")
                if not isinstance(check, str) or not check or not target:
                    discarded.append(Discarded(ref, "no check id or no target, so the locator cannot resolve"))
                    continue
                cause = found.get("CauseMetadata") or {}
                rule_id = self.check_ids.get(check, f"trivy.{check.lower()}")
                findings.append(build_finding(
                    context,
                    key=rule_id,
                    weakness_id=self.weaknesses.get(rule_id),
                    path=target,
                    tool_id=self.tool_id,
                    tool_version=self.tool_version,
                    rule_id=rule_id,
                    ruleset="trivy",
                    severity_hint=found.get("Severity"),
                    raw_ref=ref,
                    start_line=cause.get("StartLine") if isinstance(cause.get("StartLine"), int) else None,
                    end_line=cause.get("EndLine") if isinstance(cause.get("EndLine"), int) else None,
                    limitations=(f"check {check}: {found.get('Title') or 'no title'}"[:300],),
                ))
        return AdapterResult(findings=tuple(findings), received=received, discarded=tuple(discarded))


def _relative(path: str) -> str:
    return path[len("/work/src/"):] if path.startswith("/work/src/") else path
