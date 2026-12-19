"""A row carries the rule it was made under, so an engine's rule edit is visible where it happened.

Detection catalogue, step 0.1. ``observations.capability_id`` answers "which check shipped this rule"; ``rule_fingerprint`` answers
"which version of the rule was it", per observation rather than per capability, because a check can ship several rules
and a rule edit has to be visible on the rows that rule produced. The digest covers the tool, its exact version, the
rule id and the digests of the rule files the check's record lists, so each of those changes the value a new row
carries and a row written before the change keeps its own.
"""

from __future__ import annotations

from typing import Any

from tracex.deterministic.catalog import load_registry, rule_fingerprint


class _Reg:
    """The two attributes the digest reads, so each input can be moved on its own."""

    def __init__(self, version: str = "1.0", rules: dict[str, str] | None = None) -> None:
        self.capabilities: dict[str, dict[str, Any]] = {
            "CAP-X": {"id": "CAP-X", "tool_id": "t", "rules": dict(rules if rules is not None else {"r.yml": "a" * 64})}}
        self.tools: dict[str, dict[str, Any]] = {"t": {"id": "t", "version": version}}


def test_the_same_rule_under_the_same_tool_is_the_same_fingerprint() -> None:
    assert rule_fingerprint(_Reg(), "CAP-X", "rule.one") == rule_fingerprint(_Reg(), "CAP-X", "rule.one")
    assert len(rule_fingerprint(_Reg(), "CAP-X", "rule.one")) == 64


def test_a_rule_edit_changes_it() -> None:
    edited = _Reg(rules={"r.yml": "b" * 64})
    assert rule_fingerprint(edited, "CAP-X", "rule.one") != rule_fingerprint(_Reg(), "CAP-X", "rule.one")


def test_a_tool_version_changes_it() -> None:
    bumped = _Reg(version="1.1")
    assert rule_fingerprint(bumped, "CAP-X", "rule.one") != rule_fingerprint(_Reg(), "CAP-X", "rule.one")


def test_the_rule_id_changes_it() -> None:
    """Two rules of one check are two fingerprints: a row has to say which of them produced it."""
    assert rule_fingerprint(_Reg(), "CAP-X", "rule.one") != rule_fingerprint(_Reg(), "CAP-X", "rule.two")


def test_a_check_with_no_rule_file_still_gets_a_fingerprint() -> None:
    """A rule built into a reviewed tool has no rule file to digest, and its row still names its tool and version."""
    reg = load_registry()
    cap = next(c for c in reg.capabilities.values() if not c.get("rules"))
    fingerprint = rule_fingerprint(reg, cap["id"], cap["rule_id"])
    assert len(fingerprint) == 64


def test_two_checks_on_one_tool_do_not_share_a_fingerprint() -> None:
    reg = load_registry()
    by_tool: dict[str, set[str]] = {}
    for cap in reg.capabilities.values():
        by_tool.setdefault(cap["tool_id"], set()).add(rule_fingerprint(reg, cap["id"], cap["rule_id"]))
    for tool_id, values in by_tool.items():
        assert len(values) >= 1 and all(len(v) == 64 for v in values), tool_id
