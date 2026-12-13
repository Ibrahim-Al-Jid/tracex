"""The reviewer is only asked about candidates the policy left unresolved (``validation.needs_reviewer``).

``analysis._review`` builds its work list from ``validation.needs_reviewer``. Remove that read (list every cluster, or
filter some other way) and these tests fail: a validated or rejected candidate would cost a model call and be re-judged.
The model, the database and the context builder are replaced; what is under test is which candidates reach the reviewer
and that what ``apply_review`` returns is what lands in the final decisions, for those candidates only. The policy's own
fold of a verdict is pinned in test_r15_secret_pins.py and test_d5_specialists.py, not here.
"""
from __future__ import annotations

import dataclasses
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from tracex.deterministic.adjudicate import validation
from tracex.engine.stages import specialist
from tracex.engine.stages import validation as analysis

NOW = datetime(2026, 12, 3, tzinfo=UTC)
STATES = {"fp-validated": "validated", "fp-rejected": "rejected", "fp-open-a": "needs_review", "fp-open-b": "needs_review"}


def _decision(state: str) -> validation.Decision:
    return validation.Decision(state=state, level="E2", method="test", predicates=(), contradictions=(), rationale="r")


def _world(origin: str = "agent"):
    """The four candidates, every subject the same origin unless a test says otherwise (TX-042 reads it)."""
    clusters = [SimpleNamespace(fingerprint=fp, weakness_id="W", path="a.py", start_line=i, observations=())
                for i, fp in enumerate(STATES)]
    subjects = {fp: SimpleNamespace(origin=origin) for fp in STATES}
    first = {fp: _decision(st) for fp, st in STATES.items()}
    budget = SimpleNamespace(token_limit=1000, call_limit=10, remaining_tokens=1000, stopped=False,
                             usage=SimpleNamespace(calls=0))
    shares = SimpleNamespace(reviewer_pool=lambda: (10, 1000))
    profs = {analysis.REVIEWER_ID: SimpleNamespace(profile_version="v1")}
    return clusters, subjects, first, budget, shares, profs


def _call(clusters, subjects, first, budget, shares, profs, *, unavailable):
    job = SimpleNamespace(run_id=uuid.uuid4())
    seam = SimpleNamespace(sharing_now=lambda: True, model=None, generate_for=lambda *_: None)
    return analysis._review(None, job, seam, budget, profs, SimpleNamespace(weaknesses={}), None, {}, None,
                            SimpleNamespace(model_eligible_file_bytes=1), NOW, SimpleNamespace(stopped=False),
                            clusters, subjects, first, shares,
                            unavailable)


def test_the_unavailable_path_counts_only_the_unresolved_candidates_as_eligible(monkeypatch):
    monkeypatch.setattr(analysis, "record_skip", lambda *a, **k: None)
    final, records, _limits, _partial, _cancelled = _call(*_world(), unavailable=True)
    assert records[0].eligible == 2, "validated and rejected candidates are not the reviewer's to judge"
    assert {k: v.state for k, v in final.items()} == STATES


def test_the_outage_is_reported_even_when_no_candidate_is_open(monkeypatch):
    """The ordering in _review, from the other side: with every specialist failed on an unreachable model there is no
    candidate the model could have raised, so an empty todo is the outage's doing rather than the policy having settled
    every finding. Reporting no_unresolved_candidates here would tell a reader the policy decided findings that were
    never produced.

    Mutation: move the ``if specialists_unavailable`` block back below ``if not todo``: this test then reads
    no_unresolved_candidates and fails."""
    monkeypatch.setattr(analysis, "record_skip", lambda *a, **k: None)
    clusters, subjects, first, budget, shares, profs = _world()
    first = {fp: _decision("validated" if fp == "fp-validated" else "rejected") for fp in first}
    final, records, limits, partial, cancelled = _call(clusters, subjects, first, budget, shares, profs, unavailable=True)
    assert (records[0].state, records[0].reason, records[0].eligible) == ("skipped", "reviewer_not_available", 0)
    assert limits == ["AGT-003 did not run: the model could not be reached, so the rule-origin findings keep their "
                      "deterministic decisions"], limits
    assert partial and not cancelled
    assert {v.state for v in final.values()} == {"validated", "rejected"}, "the settled decisions are untouched"


def test_an_outage_on_a_repository_with_no_findings_claims_no_findings(monkeypatch):
    """The third arm of the outage limitation: nothing was found at all, so the sentence must not say the rule-origin
    findings keep their decisions. A reader of that report would be told about findings that do not exist.

    Mutation: drop the ``elif clusters`` / ``else`` split and use the findings arm whenever the todo is empty."""
    monkeypatch.setattr(analysis, "record_skip", lambda *a, **k: None)
    _clusters, _subjects, _first, budget, shares, profs = _world()
    final, records, limits, partial, cancelled = _call([], {}, {}, budget, shares, profs, unavailable=True)
    assert (records[0].state, records[0].reason, records[0].eligible) == ("skipped", "reviewer_not_available", 0)
    assert limits == ["AGT-003 did not run: the model could not be reached, and no candidate could be raised; the "
                      "deterministic results stand"], limits
    assert not final and partial and not cancelled


def test_only_unresolved_candidates_are_sent_to_the_reviewer_and_resolved_ones_are_never_touched(monkeypatch):
    sent, folded = [], []

    async def fake_run_task(prof, task, ctx, summary, model, gen, cancel):
        sent.append(task.task_id.rsplit(":", 1)[1])
        return SimpleNamespace(state="completed", reviewer=object(), model_calls=1, charged_tokens=10, reason=None)

    monkeypatch.setattr(analysis, "record_agent_run", lambda *a, **k: uuid.uuid4())
    monkeypatch.setattr(analysis, "load_committed", lambda *a, **k: None)
    monkeypatch.setattr(analysis, "commit_outcome", lambda *a, **k: None)
    monkeypatch.setattr(analysis, "evidence_item", lambda o: o)
    monkeypatch.setattr(analysis, "build_context", lambda *a, **k: None)
    monkeypatch.setattr(analysis, "AgentTask",
                        lambda key, agent, items, extra, calls, tokens: SimpleNamespace(task_id=key))
    monkeypatch.setattr(specialist, "run_task", fake_run_task)

    def fake_apply(decision, subject, review, *a, **k):
        folded.append(decision.state)
        return dataclasses.replace(decision, method="conditional_reviewer")

    monkeypatch.setattr(validation, "apply_review", fake_apply)
    final, records, _l, partial, _c = _call(*_world(), unavailable=False)
    assert sorted(sent) == ["fp-open-a", "fp-open-b"]
    assert folded == ["needs_review", "needs_review"]
    assert records[0].eligible == 2 and records[0].reviewed == 2 and not partial
    assert {k: v.state for k, v in final.items()} == STATES
    assert {k: v.method for k, v in final.items()} == {
        "fp-validated": "test", "fp-rejected": "test", "fp-open-a": "conditional_reviewer", "fp-open-b": "conditional_reviewer"}


def test_when_nothing_is_unresolved_the_reviewer_is_skipped_without_a_run(monkeypatch):
    def no_run(*a, **k):
        raise AssertionError("no reviewer run may be recorded when every candidate is resolved")

    monkeypatch.setattr(analysis, "record_agent_run", no_run)
    # The skip is recorded now (one row, state skipped) and the engine here is None, so its writer is a spy: this test
    # pins both halves - no run, and exactly one skip row carrying the reason that says why.
    skipped: list[str] = []
    monkeypatch.setattr(analysis, "record_skip", lambda *a, **k: skipped.append(a[4]))
    clusters, subjects, first, budget, shares, profs = _world()
    first = {fp: _decision("validated" if i % 2 else "rejected") for i, fp in enumerate(first)}
    final, records, limits, partial, cancelled = _call(clusters, subjects, first, budget, shares, profs, unavailable=False)
    assert records[0].state == "skipped" and records[0].reason == "no_unresolved_candidates"
    assert skipped == ["no_unresolved_candidates"], "the skip is recorded once, with the reason"
    assert not limits and not partial and not cancelled


@pytest.mark.parametrize("state,origin,expected", [
    # The whole space, not the interesting half: a rule-origin candidate can also be validated or rejected, and those
    # two rows are reachable - a rule candidate whose predicates the policy resolves never reaches a reviewer either.
    ("needs_review", "agent", True), ("needs_review", "rule", False),
    ("validated", "agent", False), ("validated", "rule", False),
    ("rejected", "agent", False), ("rejected", "rule", False),
])
def test_needs_reviewer_is_true_only_for_an_unresolved_candidate_the_model_raised(state, origin, expected):
    """TX-042: a rule-origin candidate the policy left open is not sent, because a reviewer cannot move it."""
    assert validation.needs_reviewer(_decision(state), SimpleNamespace(origin=origin)) is expected


def test_a_rule_origin_candidate_is_not_sent_while_an_agent_origin_one_is(monkeypatch):
    """The owner's decision, at the list the reviewer is given: the rule's own candidate keeps its deterministic decision.

    Before this, both unresolved candidates were sent: the reviewer spent a call on the rule's finding, which the policy
    decides from the rule, and on the model's own, which it can actually change.
    """
    sent = []

    async def fake_run_task(prof, task, ctx, summary, model, gen, cancel):
        sent.append(task.task_id.rsplit(":", 1)[1])
        return SimpleNamespace(state="completed", reviewer=object(), model_calls=1, charged_tokens=10, reason=None)

    monkeypatch.setattr(analysis, "record_agent_run", lambda *a, **k: uuid.uuid4())
    monkeypatch.setattr(analysis, "load_committed", lambda *a, **k: None)
    monkeypatch.setattr(analysis, "commit_outcome", lambda *a, **k: None)
    monkeypatch.setattr(analysis, "evidence_item", lambda o: o)
    monkeypatch.setattr(analysis, "build_context", lambda *a, **k: None)
    monkeypatch.setattr(analysis, "AgentTask",
                        lambda key, agent, items, extra, calls, tokens: SimpleNamespace(task_id=key))
    monkeypatch.setattr(specialist, "run_task", fake_run_task)
    monkeypatch.setattr(validation, "apply_review",
                        lambda decision, subject, review, *a, **k: dataclasses.replace(decision, method="conditional_reviewer"))

    clusters, subjects, first, budget, shares, profs = _world()
    subjects["fp-open-a"] = SimpleNamespace(origin="rule")  # the rule's own open candidate
    final, records, _l, _p, _c = _call(clusters, subjects, first, budget, shares, profs, unavailable=False)
    assert sent == ["fp-open-b"], "the rule-origin candidate must not cost a reviewer call"
    assert final["fp-open-a"].state == "needs_review" and final["fp-open-a"].method == "test"
    assert records[0].eligible == 1 and records[0].reviewed == 1
