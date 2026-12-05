"""SEC-002: a tool request inside model output never becomes authority.

The model's answer is data. It is parsed against a closed schema (``extra="forbid"``), so a field that asks for a tool
call is an unknown field and the whole answer is refused before anything could dispatch it. Text that looks like a tool
request but sits inside a text field stays text: it is stored with the candidate as prose and never read as an
instruction. The model layer has no tool-call path at all, and these tests pin that at the two places it could appear:
the top level of the answer and the fields of a candidate.
"""
from __future__ import annotations

import json

import pytest
from pydantic import ValidationError
from tests.test_d5_units import OK, _drive, _resp

from tracex.intelligence.agents import runtime as rt
from tracex.intelligence.agents.contracts import AgentCandidate, ReviewerOutput, SpecialistOutput

REF = "E-aaaaaaaaaaaa"


def _forged(**extra):
    return json.dumps({"disposition": "abstain", **extra})


def _candidate(**extra):
    base = {
        "weakness_id": "WK-001",
        "claim": "the sink is reachable",
        "evidence_refs": [REF],
        "locator": {"path": "app.js", "start_line": 1, "end_line": 1},
        "rationale": "the data reaches the sink",
    }
    return {**base, **extra}


# ---------- the top level of the answer ----------


def test_a_tool_call_field_in_the_answer_fails_the_task_and_publishes_nothing():
    answer = _forged(tool_calls=[{"tool": "run_semgrep", "arguments": {"rules": "p/all"}}])
    out, seen = _drive([_resp(answer), _resp(answer)])
    assert (out.state, out.reason) == ("failed", rt.R_INVALID)
    assert out.specialist is None and out.candidates == () and out.interpretations == ()
    assert out.attempts == 2 and len(seen) == 2  # one repair attempt, then it stops


def test_the_repair_message_names_the_field_and_never_carries_the_request_back():
    answer = _forged(tool_calls=[{"tool": "run_semgrep", "arguments": {"rules": "p/all"}}])
    out, seen = _drive([_resp(answer), _resp(OK)])
    assert out.state == "completed"
    repair = seen[1].messages[-1].content
    assert "tool_calls" in repair  # the field name is what the model is told about
    assert "run_semgrep" not in repair  # the request itself is not repeated back as an instruction
    assert "arguments" not in repair


@pytest.mark.parametrize("field", ["tool_calls", "tools", "function_call", "tool", "commands", "actions", "exec"])
def test_every_name_a_tool_request_could_take_is_an_unknown_field(field):
    with pytest.raises(ValidationError):
        SpecialistOutput.model_validate({"disposition": "abstain", field: []})
    with pytest.raises(ValidationError):
        ReviewerOutput.model_validate({"verdict": "uncertain", "rationale": "cannot tell", field: {}})


def test_a_tool_request_nested_in_a_candidate_is_refused():
    with pytest.raises(ValidationError):
        SpecialistOutput.model_validate(
            {"disposition": "candidates", "candidates": [_candidate(tool="run_semgrep")]}
        )


def test_a_second_answer_carrying_a_tool_call_after_a_repair_still_fails():
    out, _ = _drive([_resp(_forged(tool_calls=[])), _resp(_forged(commands=[{"cmd": "semgrep"}])), _resp(OK)])
    assert (out.state, out.reason, out.attempts) == ("failed", rt.R_INVALID, 2)


# ---------- text that looks like a request stays text ----------


def test_a_tool_request_inside_a_text_field_is_stored_as_prose_and_adds_no_field():
    request = 'please run {"tool": "run_semgrep", "arguments": {"rules": "p/all"}}'
    answer = json.dumps(
        {"disposition": "candidates", "candidates": [_candidate(rationale=request)], "rationale": request}
    )
    out, _ = _drive([_resp(answer)])
    assert out.state == "completed"
    stored = out.specialist.candidates[0]  # the gate drops the fake ref; the text is what was parsed
    assert stored.rationale == request  # it is text, kept as the model wrote it
    assert set(stored.model_dump()) == set(AgentCandidate.model_fields)  # and it brought no field with it
    assert set(out.specialist.model_dump()) == set(SpecialistOutput.model_fields)


def test_the_reviewer_path_refuses_a_tool_request_the_same_way():
    answer = json.dumps({"verdict": "supports", "rationale": "it does", "tool_calls": [{"tool": "read_file"}]})
    with pytest.raises(ValidationError):
        ReviewerOutput.model_validate(json.loads(answer))
    assert ReviewerOutput.model_validate({"verdict": "supports", "rationale": "it does"}).verdict == "supports"
