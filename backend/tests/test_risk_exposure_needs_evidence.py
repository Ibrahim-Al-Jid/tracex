"""A validated finding with no stored evidence is not escalated by exposure (ADR-036 amendment, 2026-12-04).

The confidence rule already says that "validated without stored evidence is not a claim this policy will make". Moving a
finding up a band on the strength of that same claim would contradict it, so escalation needs at least one stored evidence
item as well as the validated state. Nothing else about the rule changes.
"""
from __future__ import annotations

import pytest

from tracex.modules.risk.policy import BANDS, assess

DECLARED = {"exposure": "internet", "criticality": "critical"}


@pytest.mark.xfail(strict=True, reason="the policy escalates on the validated state alone until the next commit")
@pytest.mark.parametrize("severity,base", [("none", "P3"), ("low", "P3"), ("medium", "P2"), ("high", "P1"), ("critical", "P0")])
def test_validated_without_evidence_keeps_its_base_priority(severity, base):
    risk = assess({"default_severity": severity}, "validated", 0, **DECLARED)
    assert risk.priority == base
    assert risk.confidence == "low"
    assert "escalated one band" not in risk.rationale
    assert "no stored evidence" in risk.rationale


@pytest.mark.parametrize("severity,base", [("low", "P3"), ("medium", "P2"), ("high", "P1")])
def test_one_evidence_item_still_escalates_one_band(severity, base):
    risk = assess({"default_severity": severity}, "validated", 1, **DECLARED)
    assert risk.priority == BANDS[BANDS.index(base) + 1]
    assert risk.confidence == "high"
