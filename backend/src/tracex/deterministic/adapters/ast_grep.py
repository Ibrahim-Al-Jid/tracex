"""ast-grep: one finding per rule match, from a second pattern engine that is not a Semgrep fork.

ast-grep's JSON is an array of matches, and its line and column numbers are zero-based, so the line is raised by one
here and the column is kept: a finding whose locator is off by one line is worse than no finding, because it points a
reviewer at the wrong code and looks right. The adapter was written against the documented JSON of the pinned version
and its conformance fixtures are authored to that shape rather than captured from a run, because the binary is not
installed in this environment; that is recorded as a limitation of the fixtures, not of the adapter.
"""

from __future__ import annotations

from tracex.deterministic.adapters.base import (
    Adapter,
    AdapterRefused,
    AdapterResult,
    Discarded,
    RunContext,
    Unmapped,
    build_finding,
    load_json,
    payload_hash,
)


class AstGrepAdapter(Adapter):
    tool_id = "ast-grep"
    tool_version = "0.38.5"
    tested_versions = ("0.38.5",)
    cannot_express = (
        "a rule's precision, which is a property of the rule and not of one match",
        "data flow the pattern does not itself encode",
        "the files it read, because it reports matches and not the tree it walked",
    )

    def convert(self, payload: bytes, context: RunContext) -> AdapterResult:
        data = load_json(payload, tool_id=self.tool_id)
        if not isinstance(data, list):
            raise AdapterRefused("malformed", "ast-grep output is not a list")
        findings, unmapped, discarded = [], [], []
        for index, match in enumerate(data):
            ref = f"[{index}]"
            if not isinstance(match, dict):
                discarded.append(Discarded(ref, "match is not an object"))
                continue
            path = match.get("file")
            if not isinstance(path, str) or not path:
                discarded.append(Discarded(ref, "no path, so the locator cannot resolve"))
                continue
            rule_id = match.get("ruleId")
            if not isinstance(rule_id, str) or not rule_id:
                unmapped.append(Unmapped(ref, payload_hash(match), "the match names no rule"))
                continue
            region = match.get("range") or {}
            start, end = region.get("start") or {}, region.get("end") or {}
            findings.append(build_finding(
                context,
                key=rule_id,
                weakness_id=self.weaknesses.get(rule_id),
                path=_relative(path),
                tool_id=self.tool_id,
                tool_version=self.tool_version,
                rule_id=rule_id,
                ruleset="ast-grep",
                severity_hint=match.get("severity"),
                raw_ref=ref,
                # Zero-based in the tool's output, one-based in the schema: the one place this adapter must translate.
                start_line=_line(start), start_column=start.get("column") if isinstance(start.get("column"), int) else None,
                end_line=_line(end), end_column=end.get("column") if isinstance(end.get("column"), int) else None,
                snippet=match.get("lines") if isinstance(match.get("lines"), str) else None,
                limitations=(f"language {match.get('language')}",) if isinstance(match.get("language"), str) else (),
            ))
        return AdapterResult(findings=tuple(findings), received=len(data), unmapped=tuple(unmapped),
                             discarded=tuple(discarded))


def _line(position: object) -> int | None:
    """ast-grep counts lines from zero; the schema counts from one, so an unshifted line would point a line too high."""
    if isinstance(position, dict) and isinstance(position.get("line"), int):
        return int(position["line"]) + 1
    return None


def _relative(path: str) -> str:
    return path[len("/work/src/"):] if path.startswith("/work/src/") else path
