"""Semgrep Community Edition: one finding per rule match, plus the files it says it scanned.

The engine reports its own version, so output from a version the adapter was not tested against is refused rather than
converted. The tool definition runs the engine with ``--disable-nosem``, so a match suppressed in the source is still a
finding here, and with only ``/work/rules`` as its config, so no registry rule can reach the run.
"""

from __future__ import annotations

from typing import Any

from tracex.core.findings import Weakness
from tracex.deterministic.adapters.base import (
    Adapter,
    AdapterRefused,
    AdapterResult,
    Discarded,
    RunContext,
    Unmapped,
    build_finding,
    check_version,
    load_json,
    payload_hash,
)


class SemgrepAdapter(Adapter):
    tool_id = "semgrep"
    tool_version = "1.187.0"
    tested_versions = ("1.187.0",)
    cannot_express = (
        "a rule's precision, which is a property of the rule and not of one match",
        "data flow the rule does not itself encode",
        "whether a match is reachable from an entry point",
    )

    def convert(self, payload: bytes, context: RunContext) -> AdapterResult:
        data = load_json(payload, tool_id=self.tool_id)
        if not isinstance(data, dict):
            raise AdapterRefused("malformed", "semgrep output is not an object")
        check_version(data.get("version"), self.tested_versions, tool_id=self.tool_id)
        version = str(data.get("version") or self.tool_version)

        # A file the engine could not parse is a limitation on every finding in the run, not silence: the finding's
        # own limitations say so, which is what the plan asks a limitation to be.
        partial = tuple(
            f"semgrep reported {error.get('type', 'an error')} on {_relative(str(error.get('path') or 'an unknown file'))}"
            for error in data.get("errors") or [] if isinstance(error, dict)
        )[:20]

        findings, unmapped, discarded = [], [], []
        results = data.get("results") or []
        for index, result in enumerate(results):
            ref = f"results[{index}]"
            if not isinstance(result, dict):
                discarded.append(Discarded(ref, "result is not an object"))
                continue
            path = result.get("path")
            if not isinstance(path, str) or not path:
                discarded.append(Discarded(ref, "no path, so the locator cannot resolve"))
                continue
            check_id = result.get("check_id")
            if not isinstance(check_id, str) or not check_id:
                unmapped.append(Unmapped(ref, payload_hash(result), "the match names no rule"))
                continue
            extra = result.get("extra") or {}
            metadata = extra.get("metadata") or {}
            weakness = _weakness(metadata, extra.get("message"))
            start, end = result.get("start") or {}, result.get("end") or {}
            findings.append(build_finding(
                context,
                key=weakness.weakness_id if weakness and weakness.weakness_id else check_id,
                weakness_id=weakness.weakness_id if weakness else self.weaknesses.get(check_id),
                path=_relative(path),
                tool_id=self.tool_id,
                tool_version=version,
                rule_id=check_id,
                ruleset="semgrep",
                severity_hint=extra.get("severity"),
                raw_ref=ref,
                start_line=start.get("line") if isinstance(start.get("line"), int) else None,
                start_column=start.get("col") if isinstance(start.get("col"), int) else None,
                end_line=end.get("line") if isinstance(end.get("line"), int) else None,
                end_column=end.get("col") if isinstance(end.get("col"), int) else None,
                weakness=weakness,
                snippet=extra.get("lines") if isinstance(extra.get("lines"), str) else None,
                limitations=partial,
            ))
        return AdapterResult(
            findings=tuple(findings),
            received=len(results),
            unmapped=tuple(unmapped),
            discarded=tuple(discarded),
            scanned=tuple(_relative(p) for p in (data.get("paths") or {}).get("scanned") or [] if isinstance(p, str)),
        )


def _weakness(metadata: dict[str, Any], message: Any) -> Weakness | None:
    """The catalogue row the rule itself declares, and nothing else: an adapter that guesses a weakness has broken the seam."""
    weakness_id = metadata.get("weakness_id")
    if not isinstance(weakness_id, str) or not weakness_id:
        return None
    cwes = metadata.get("cwe") or []
    if isinstance(cwes, str):
        cwes = [cwes]
    return Weakness(
        weakness_id=weakness_id,
        cwes=tuple(c for c in cwes if isinstance(c, str))[:8],
        family="rule",
        title=str(message)[:300] if isinstance(message, str) and message else None,
    )


def _relative(path: str) -> str:
    """Tools emit absolute sandbox paths; an unrewritten one silently loses the evidence link."""
    return path[len("/work/src/"):] if path.startswith("/work/src/") else path
