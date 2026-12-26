"""Gitleaks: one observation per reported secret, never the secret itself.

Declared file coverage and skip semantics (UNC-02), and what the evidence for this statement is. The pinned binary is
8.30.1 with the default config it embeds (``catalog/advisories/gitleaks-config``, and the register beside it). Its JSON
report is a list of findings, and a finding carries the rule id, the file, the line span and the matched text; there is
no field that names the files the run read, and no field that reports a file it skipped. That is what this module's
``scanned=None`` states, and it is the conclusion ``tests/test_gitleaks_tool.py`` pins.

What that does not establish: whether the tool skips any class of file - binary, oversized, excluded by a rule's own
allowlist - and how many, because its report does not say. That question is unverified rather than answered, and no
coverage record here claims it: the check is recorded as executed with no file count, never as a tree fully read.
"""

from __future__ import annotations

from typing import Any

from tracex.deterministic.dispatch.failure import ToolFailure
from tracex.deterministic.dispatch.normalizers.common import _strip_src
from tracex.deterministic.dispatch.normalizers.contract import ToolOutput


def _gitleaks(data: Any, tool: dict[str, Any]) -> ToolOutput:
    """One observation per reported secret, carrying where it is and which rule found it, and never the secret.

    Gitleaks reports a list rather than an object, and each entry carries the matched text, the secret and often the
    author and email from a commit. None of that reaches a finding: the locator is a path, a line range and the rule,
    and the payload is empty on purpose, so a secret cannot leave the sandbox inside an observation or a report. The
    tool is also run with --redact; this is the second lock on the same door.
    """
    if not isinstance(data, list):
        raise ToolFailure("tool_reported_unexpected_output", "gitleaks output is not a list", tool="gitleaks")
    observations: list[dict[str, Any]] = []
    for entry in data:
        if not isinstance(entry, dict):
            raise ToolFailure("tool_reported_unexpected_output", "gitleaks entry is not an object", tool="gitleaks")
        rule = entry.get("RuleID")
        path = entry.get("File")
        if not isinstance(rule, str) or not rule or not isinstance(path, str) or not path:
            raise ToolFailure("tool_reported_unexpected_output", "gitleaks entry has no rule or path", tool="gitleaks")
        # The rule a capability ships is namespaced by its tool: gitleaks reports `aws-access-token`, the registry knows
        # `gitleaks.aws-access-token`. An unprefixed id is an unregistered check, which the boundary drops, so a finding
        # would be found and never published. Trivy's normaliser writes its id the same way.
        rule_id = f"gitleaks.{rule}"
        observations.append({
            # The weakness the tool record declares for this rule, for the same reason trivy's normaliser now fills it:
            # an observation with no weakness cannot be bound to the candidate it is evidence for.
            "kind": "secret_match", "rule_id": rule_id,
            "weakness_id": (tool.get("builtin_rules") or {}).get(rule_id),
            "locator": {"path": _strip_src(path), "start_line": entry.get("StartLine"),
                        "end_line": entry.get("EndLine")},
            # The identity is the file the secret was found in, and nothing that moves when the file is edited: the
            # rule id and the line number used to be part of it, so the same secret became a new finding when a line
            # above it was added, and a second rule matching the same secret split it in two (ERR-17).
            "identity": _strip_src(path),
            "payload": {},
        })
    observations.sort(key=lambda o: (o["locator"]["path"], str(o["locator"]["start_line"]), o["rule_id"]))
    # Gitleaks reports what it found, not what it read. None says exactly that, so coverage records the check as
    # executed without a file count instead of claiming the whole tree was read (ERR-01).
    return ToolOutput(observations=observations, scanned=None, reported=len(data))


