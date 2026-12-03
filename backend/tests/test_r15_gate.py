"""R1.5 defect M2: the specialist evidence gate, one test per drop reason (no database, no sandbox)."""
from __future__ import annotations

import dataclasses

import pytest
from tests.test_d5_units import SRC, _item, _task, _world

from tracex.intelligence.agents import context as ctxmod
from tracex.intelligence.agents import runtime as rt
from tracex.intelligence.agents.contracts import AgentCandidate, Interpretation, SpecialistOutput


def _cand(ref, *, wk="WK-001", path="app.js", start=3, end=3):
    return AgentCandidate.model_validate({
        "weakness_id": wk, "claim": "another setting", "evidence_refs": [ref],
        "locator": {"path": path, "start_line": start, "end_line": end}, "rationale": "similar"})


def _gate(tmp_path, cand, item=None, content=b"a\nb\nc\nd\ne\nf\ng\n"):
    root, files = _world(tmp_path, content)
    item = item or _item(line=3)
    task = _task(item)
    ctx = ctxmod.build_context(SRC, task, root=root, files=files, index=None, weaknesses={}, max_file_bytes=10**6, share_code=True)
    out = SpecialistOutput(disposition="candidates", candidates=(cand(item.ref) if callable(cand) else cand,))
    return rt._gate_specialist(SRC, task, ctx, out)


def test_a_claim_on_the_cited_lines_is_accepted(tmp_path):
    cands, _, dropped = _gate(tmp_path, lambda ref: _cand(ref, start=2, end=4))
    assert len(cands) == 1 and not dropped


def test_a_claim_about_lines_the_evidence_does_not_touch_is_dropped(tmp_path):
    _, _, dropped = _gate(tmp_path, lambda ref: _cand(ref, start=6, end=7))
    assert dropped == ("locator_not_on_evidence",)


def test_evidence_of_one_weakness_cannot_back_another_weakness(tmp_path):
    cands, _, dropped = _gate(tmp_path, lambda ref: _cand(ref, wk="WK-002"), item=_item(line=3, wk="WK-001"))
    # WK-002 is not a weakness of the task, so this is the weakness_outside_task reason (the mismatch check is the next test)
    assert cands == () and dropped == ("weakness_outside_task",)


def test_the_weakness_mismatch_check_fires_when_the_task_holds_both_weaknesses(tmp_path):
    root, files = _world(tmp_path)
    a, b = _item(line=3, wk="WK-001"), _item(line=5, wk="WK-002")
    task = _task(a, b)
    ctx = ctxmod.build_context(SRC, task, root=root, files=files, index=None, weaknesses={}, max_file_bytes=10**6, share_code=True)
    cand = _cand(a.ref, wk="WK-002", start=3, end=3)
    _, _, dropped = rt._gate_specialist(SRC, task, ctx, SpecialistOutput(disposition="candidates", candidates=(cand,)))
    assert dropped == ("evidence_weakness_mismatch",)


def test_an_unknown_ref_is_dropped(tmp_path):
    _, _, dropped = _gate(tmp_path, lambda ref: _cand("E-000000000000"))
    assert dropped == ("unknown_evidence_ref",)


def test_a_claim_over_another_file_is_dropped(tmp_path):
    _, _, dropped = _gate(tmp_path, lambda ref: _cand(ref, path="other.js"))
    assert dropped == ("locator_file_mismatch",)



# ---------- the overlap boundary: the claimed lines must touch the cited observation (evidence is on line 3) ----------


@pytest.mark.parametrize(("start", "end"), [(3, 3), (1, 3), (3, 5), (2, 4)])
def test_a_claim_touching_the_evidence_line_at_either_edge_is_accepted(tmp_path, start, end):
    cands, _, dropped = _gate(tmp_path, lambda ref: _cand(ref, start=start, end=end))
    assert len(cands) == 1 and dropped == ()


@pytest.mark.parametrize(("start", "end"), [(4, 4), (4, 6), (2, 2), (1, 2)])
def test_a_claim_on_the_line_next_to_the_evidence_is_dropped(tmp_path, start, end):
    cands, _, dropped = _gate(tmp_path, lambda ref: _cand(ref, start=start, end=end))
    assert cands == () and dropped == ("locator_not_on_evidence",)


# ---------- one test per remaining drop reason, each asserting the exact dropped tuple ----------


def _world_gate(tmp_path, items, profile=SRC, content=b"a\nb\nc\nd\ne\nf\ng\n"):
    root, files = _world(tmp_path, content)
    task = _task(*items)
    ctx = ctxmod.build_context(profile, task, root=root, files=files, index=None, weaknesses={}, max_file_bytes=10**6, share_code=True)
    return task, ctx


def _limited(**limits):
    return SRC.model_copy(update={"limits": SRC.limits.model_copy(update=limits)})


def test_a_claim_outside_the_shown_source_is_dropped(tmp_path):
    item = _item(line=3)
    task, ctx = _world_gate(tmp_path, [item])
    narrow = dataclasses.replace(ctx, spans=(ctxmod.Span("app.js", 3, 3),))  # the model saw line 3 only
    out = SpecialistOutput(disposition="candidates", candidates=(_cand(item.ref, start=2, end=4),))
    cands, _, dropped = rt._gate_specialist(SRC, task, narrow, out)
    assert cands == () and dropped == ("locator_outside_shown_source",)
    inside = SpecialistOutput(disposition="candidates", candidates=(_cand(item.ref, start=3, end=3),))
    cands, _, dropped = rt._gate_specialist(SRC, task, narrow, inside)
    assert len(cands) == 1 and dropped == ()


def test_a_profile_that_may_not_propose_candidates_has_every_candidate_dropped(tmp_path):
    item = _item(line=3)
    profile = _limited(may_propose_candidates=False, max_candidates=0)
    task, ctx = _world_gate(tmp_path, [item])
    out = SpecialistOutput(disposition="candidates", candidates=(_cand(item.ref),))
    cands, _, dropped = rt._gate_specialist(profile, task, ctx, out)
    assert cands == () and dropped == ("candidates_not_allowed",)


def test_candidates_beyond_the_profile_limit_are_dropped_as_over_limit(tmp_path):
    item = _item(line=3)
    profile = _limited(max_candidates=1)
    task, ctx = _world_gate(tmp_path, [item])
    first, second = _cand(item.ref, start=3, end=3), _cand(item.ref, start=2, end=3)
    out = SpecialistOutput(disposition="candidates", candidates=(first, second))
    cands, _, dropped = rt._gate_specialist(profile, task, ctx, out)
    assert cands == (first,) and dropped == ("over_limit",)


def _interp(ref, text="the setting is read from the environment"):
    return Interpretation.model_validate({"evidence_ref": ref, "text": text})


def test_an_interpretation_of_shown_evidence_is_kept(tmp_path):
    item = _item(line=3)
    task, ctx = _world_gate(tmp_path, [item])
    it = _interp(item.ref)
    _, interps, dropped = rt._gate_specialist(SRC, task, ctx, SpecialistOutput(disposition="candidates", interpretations=(it,)))
    assert interps == (it,) and dropped == ()


def test_an_interpretation_of_an_unknown_ref_is_dropped(tmp_path):
    task, ctx = _world_gate(tmp_path, [_item(line=3)])
    out = SpecialistOutput(disposition="candidates", interpretations=(_interp("E-000000000000"),))
    _, interps, dropped = rt._gate_specialist(SRC, task, ctx, out)
    assert interps == () and dropped == ("unknown_evidence_ref",)


def test_an_interpretation_of_evidence_the_model_was_not_shown_is_dropped(tmp_path):
    item = _item(line=3)
    task, ctx = _world_gate(tmp_path, [item])
    unseen = dataclasses.replace(ctx, included_refs=())  # in the task, but its context never reached the model
    out = SpecialistOutput(disposition="candidates", interpretations=(_interp(item.ref),))
    _, interps, dropped = rt._gate_specialist(SRC, task, unseen, out)
    assert interps == () and dropped == ("evidence_not_shown",)


def test_interpretations_beyond_the_profile_limit_are_dropped_as_over_limit(tmp_path):
    item = _item(line=3)
    profile = _limited(max_interpretations=1)
    task, ctx = _world_gate(tmp_path, [item])
    one, two = _interp(item.ref), _interp(item.ref, "a second reading of it")
    out = SpecialistOutput(disposition="candidates", interpretations=(one, two))
    _, interps, dropped = rt._gate_specialist(profile, task, ctx, out)
    assert interps == (one,) and dropped == ("over_limit",)
