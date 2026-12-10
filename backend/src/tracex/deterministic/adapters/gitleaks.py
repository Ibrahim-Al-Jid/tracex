"""Gitleaks: one finding per reported secret, and never the secret itself.

Gitleaks reports a list rather than an object and says nothing about its own version, so the pinned version from the
tool definition is the one recorded. The matched text, the secret and the commit author stay in the sandbox: the
finding carries a path, a line range and a rule id, and nothing that could put a credential in a report. The tool is
also run with ``--redact``; this is the second lock on the same door.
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


class GitleaksAdapter(Adapter):
    tool_id = "gitleaks"
    tool_version = "8.30.1"
    tested_versions = ("8.30.1",)
    cannot_express = (
        "whether a secret is live: verification needs network egress the sandbox does not have",
        "which files it read, because it reports what it found and not what it scanned",
        "the commit a secret came from, which never leaves the sandbox",
    )

    def convert(self, payload: bytes, context: RunContext) -> AdapterResult:
        data = load_json(payload, tool_id=self.tool_id)
        if not isinstance(data, list):
            raise AdapterRefused("malformed", "gitleaks output is not a list")
        findings, discarded = [], []
        for index, entry in enumerate(data):
            ref = f"[{index}]"
            if not isinstance(entry, dict):
                discarded.append(Discarded(ref, "entry is not an object"))
                continue
            rule, path = entry.get("RuleID"), entry.get("File")
            if not isinstance(rule, str) or not rule:
                discarded.append(Discarded(ref, "entry names no rule"))
                continue
            if not isinstance(path, str) or not path:
                discarded.append(Discarded(ref, "no path, so the locator cannot resolve"))
                continue
            findings.append(build_finding(
                context,
                # The registry knows a shipped rule as gitleaks.<rule>, so an unprefixed id would be dropped at the
                # boundary as an unregistered check and the finding would never be published.
                key=f"gitleaks.{rule}",
                weakness_id=self.weaknesses.get(f"gitleaks.{rule}"),
                path=_relative(path),
                tool_id=self.tool_id,
                tool_version=self.tool_version,
                rule_id=f"gitleaks.{rule}",
                ruleset="gitleaks",
                severity_hint=None,
                raw_ref=ref,
                start_line=entry.get("StartLine") if isinstance(entry.get("StartLine"), int) else None,
                start_column=entry.get("StartColumn") if isinstance(entry.get("StartColumn"), int) else None,
                end_line=entry.get("EndLine") if isinstance(entry.get("EndLine"), int) else None,
                end_column=entry.get("EndColumn") if isinstance(entry.get("EndColumn"), int) else None,
                limitations=("the secret itself is not carried: the finding says where it is, not what it is",),
            ))
        return AdapterResult(findings=tuple(findings), received=len(data), discarded=tuple(discarded))


def _relative(path: str) -> str:
    return path[len("/work/src/"):] if path.startswith("/work/src/") else path
