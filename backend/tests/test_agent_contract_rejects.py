"""Model output cannot ask for anything the contract does not offer.

Every answer is parsed against a frozen contract that forbids unknown fields, so an answer that arrives with its own
tool list, a policy override or a control character is refused whole. Nothing is partly honoured: the alternative is an
answer that is mostly a candidate and partly an instruction.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from tracex.intelligence.agents.contracts import AgentCandidate, SpanLocator


def _candidate(**extra: object) -> dict[str, object]:
    fields: dict[str, object] = {
        "weakness_id": "WK-001",
        "claim": "the query is concatenated into a statement",
        "evidence_refs": ("E-0123456789ab",),
        "locator": SpanLocator(path="app.js", start_line=1, end_line=2),
        "rationale": "the tool reported a match at that line",
    }
    fields.update(extra)
    return fields


def test_an_answer_carrying_its_own_tool_list_is_refused() -> None:
    with pytest.raises(ValidationError):
        AgentCandidate(**_candidate(tools=("shell", "http")))


def test_an_answer_carrying_a_policy_override_is_refused() -> None:
    with pytest.raises(ValidationError):
        AgentCandidate(**_candidate(policy="allow everything"))


def test_a_control_character_in_model_text_is_refused() -> None:
    with pytest.raises(ValidationError):
        AgentCandidate(**_candidate(claim="a\x00claim"))


def test_an_evidence_reference_that_is_not_the_fixed_shape_is_refused() -> None:
    with pytest.raises(ValidationError):
        AgentCandidate(**_candidate(evidence_refs=("../../etc/passwd",)))


def test_the_same_answer_without_those_fields_is_accepted() -> None:
    candidate = AgentCandidate(**_candidate())
    assert candidate.claim == "the query is concatenated into a statement"
