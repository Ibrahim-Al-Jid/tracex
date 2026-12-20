"""Confidence comes from one rule, and the branches that repeated it are gone (IMP-54).

``assess`` had three branches for confidence of which two both answered "low": validated without stored evidence, and
everything that was not validated. The outcomes are unchanged; this pins them so the collapse is provably behaviour
preserving.
"""
from __future__ import annotations

import pytest

from tracex.deterministic.adjudicate.risk import assess


@pytest.mark.parametrize(("state", "evidence", "expected"), [
    ("validated", 1, "high"),
    ("validated", 3, "high"),
    ("validated", 0, "low"),
    ("needs_review", 1, "low"),
    ("needs_review", 0, "low"),
    ("rejected", 1, "low"),
    ("candidate", 0, "low"),
])
def test_confidence_is_high_only_for_a_validated_finding_with_evidence(state: str, evidence: int, expected: str) -> None:
    assert assess({"default_severity": "high"}, state, evidence).confidence == expected
