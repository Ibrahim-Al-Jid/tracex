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


def _world():
    clusters = [SimpleNamespace(fingerprint=fp, weakness_id="W", path="a.py", start_line=i, observations=())
                for i, fp in enumerate(STATES)]
    subjects = {fp: SimpleNamespace(origin="rule") for fp in STATES}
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
    clusters, subjects, first, budget, shares, profs = _world()
    first = {fp: _decision("validated" if i % 2 else "rejected") for i, fp in enumerate(first)}
    final, records, limits, partial, cancelled = _call(clusters, subjects, first, budget, shares, profs, unavailable=False)
    assert records[0].state == "skipped" and records[0].reason == "no_unresolved_candidates"
    assert not limits and not partial and not cancelled


@pytest.mark.parametrize("state,expected", [("needs_review", True), ("validated", False), ("rejected", False)])
def test_needs_reviewer_is_true_only_for_needs_review(state, expected):
    assert validation.needs_reviewer(_decision(state)) is expected
