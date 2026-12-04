"""Exposure escalation (ADR-036, risk-policy-3) over every cell, not a sample.

`test_risk_exposure.py` checks the boundaries it names. This file runs the whole grid of inputs the policy can be handed and
compares each answer with a second, written-out statement of the rule, so a cell nobody thought of cannot move. Exposure is a
declaration the asset owner makes, so there is no detection to score: what is measured is that the declaration does exactly what
ADR-036 says and nothing else. Pure policy, no database.
"""
from __future__ import annotations

import itertools

import pytest

from tracex.modules.risk.policy import BANDS, CRITICALITIES, EXPOSURES, PRIORITY_BY_SEVERITY, SEVERITIES, assess

STATES = ("validated", "needs_review", "candidate", "rejected", "not_a_known_state")
EVIDENCE = (0, 1)
# values outside the enums are included on purpose: a stored value the policy does not know must not escalate
EXPOSURE_VALUES = (*EXPOSURES, "external", "")
CRITICALITY_VALUES = (*CRITICALITIES, "very-critical", "")
SEVERITY_VALUES = (*SEVERITIES, "bogus", None)
GRID = list(itertools.product(SEVERITY_VALUES, STATES, EVIDENCE, EXPOSURE_VALUES, CRITICALITY_VALUES))


def _weakness(severity):
    return None if severity is None else {"default_severity": severity}


def _base(severity, state):
    """The priority before any declaration, written out from the rule and not read from the code under test."""
    if state == "rejected":
        return "excluded"
    if state in ("needs_review", "candidate") or severity not in SEVERITIES:
        return "triage"
    return PRIORITY_BY_SEVERITY[severity]


def _expected(severity, state, exposure, criticality):
    base = _base(severity, state)
    if base in BANDS and state == "validated" and exposure == "internet" and criticality == "critical":
        return BANDS[min(BANDS.index(base) + 1, 3)]
    return base


def test_the_grid_is_large_enough_to_mean_something():
    assert len(GRID) == 7 * 5 * 2 * 5 * 7  # 2,450 inputs


@pytest.mark.parametrize("severity", SEVERITY_VALUES)
def test_every_cell_gives_the_rule_s_answer_and_never_lowers_a_priority(severity):
    for _, state, evidence, exposure, criticality in (g for g in GRID if g[0] == severity):
        risk = assess(_weakness(severity), state, evidence, exposure=exposure, criticality=criticality)
        undeclared = assess(_weakness(severity), state, evidence)
        want = _expected(severity, state, exposure, criticality)
        cell = (severity, state, evidence, exposure, criticality)
        assert risk.priority == want, cell
        assert undeclared.priority == _base(severity, state), cell
        if want in BANDS and undeclared.priority in BANDS:
            assert BANDS.index(risk.priority) - BANDS.index(undeclared.priority) in (0, 1), cell  # one band at most, never down
        assert risk.severity == undeclared.severity and risk.confidence == undeclared.confidence, cell  # only the priority moves
        gate_met = state == "validated" and exposure == "internet" and criticality == "critical" and undeclared.priority in BANDS
        assert ("escalated one band" in risk.rationale) == gate_met, cell


def test_exactly_one_declaration_escalates_and_only_a_validated_finding_on_a_reviewed_severity():
    moved = {(s, st, ev, ex, cr) for s, st, ev, ex, cr in GRID
             if assess(_weakness(s), st, ev, exposure=ex, criticality=cr).priority != _base(s, st)}
    assert {(ex, cr) for _, _, _, ex, cr in moved} == {("internet", "critical")}
    assert {st for _, st, _, _, _ in moved} == {"validated"}
    assert {s for s, _, _, _, _ in moved} == {"none", "low", "medium", "high"}  # P0 stays P0; severity none is a P3
    assert all(_expected(*m[:2], m[3], m[4]) != _base(*m[:2]) for m in moved)


def test_severity_none_is_a_p3_and_moves_like_low_and_p0_does_not_move():
    assert assess({"default_severity": "none"}, "validated", 1, exposure="internet", criticality="critical").priority == "P2"
    assert assess({"default_severity": "critical"}, "validated", 1, exposure="internet", criticality="critical").priority == "P0"


def test_a_validated_finding_with_no_stored_evidence_is_escalated_while_its_confidence_stays_low():
    """Recorded as the policy behaves today. ADR-036 gates on the validation state alone, and confidence is not an input."""
    risk = assess({"default_severity": "medium"}, "validated", 0, exposure="internet", criticality="critical")
    assert (risk.priority, risk.confidence) == ("P1", "low")
