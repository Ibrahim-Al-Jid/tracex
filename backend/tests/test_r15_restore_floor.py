"""R1.5 close-out: the restored budget never refunds spend (_restored_budget), pinned term by term.

Each test names the mutation it kills. The model_usage rows are the account of dispatched calls; the agent row's own
usage covers a call whose usage row could not be written, and records the hard stop."""
from __future__ import annotations

import asyncio
import json
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text
from tests.test_foundation_units import NOW
from tests.test_model_usage import CONNECTION, _gateway, _request
from tests.test_r15_last_proofs import _usage_row
from tests.test_r15_proofs import _job
from tests.test_r15_usage import _Sink

from tracex.core.limits import load_limits
from tracex.engine.run import _restored_budget
from tracex.infrastructure.jobs import leases
from tracex.modules.reviews import stages as stage_rows


def _agent_row(engine, job, *, agent_id="AGT-003", task_key="review", unit="d5:AGT-003:review", state="failed", usage=None):
    with engine.begin() as c:
        stage_rows.ensure(c, job.project_id, job.run_id)
        stage = c.execute(text("SELECT id FROM stage_runs WHERE run_id=:r AND stage_id='validation'"), {"r": job.run_id}).scalar_one()
        return c.execute(
            text("INSERT INTO agent_runs(project_id,run_id,stage_run_id,profile_version,budget,state,usage,agent_id,task_key,"
                 "unit_id,attempt) VALUES (:p,:r,:s,'v1','{}'::jsonb,:st,CAST(:u AS jsonb),:a,:k,:un,1) RETURNING id"),
            {"p": job.project_id, "r": job.run_id, "s": stage, "st": state, "a": agent_id, "k": task_key, "un": unit,
             "u": json.dumps(usage or {})}).scalar_one()


@pytest.mark.parametrize("outcome", ["unknown", "settled", "abandoned", "rejected"])
def test_repair_after_a_recorded_first_call_survives_a_worker_crash(engine, outcome):
    """The first call made it into model_usage. The second never got that far."""
    job = _job(engine)
    limits = load_limits()
    first = _restored_budget(engine, job, limits)
    agent = _agent_row(engine, job, state="running")
    initial = first.reserve(500)
    assert initial is not None
    first.settle(initial, 100, Decimal("0.01"))
    _usage_row(engine, job, agent, cost=Decimal("0.01"), charged=100)
    repair = first.reserve(700)
    assert repair is not None
    if outcome == "settled":
        first.settle(repair, 220, Decimal("0.02"))
    elif outcome == "abandoned":
        first.abandon(repair)
    elif outcome == "rejected":
        first.release(repair)
    with engine.begin() as c:
        winner = leases.claim_next(c, "w2", NOW + timedelta(minutes=5), 60)
    assert isinstance(winner, leases.ClaimedJob)
    restored = _restored_budget(engine, winner, limits).usage
    assert restored.calls == (1 if outcome == "abandoned" else 2)
    assert restored.charged_tokens == {"unknown": 800, "settled": 320, "abandoned": 100, "rejected": 100}[outcome]
    assert restored.cost == Decimal("0.03" if outcome == "settled" else "0.01")
    # A late sink write after the worker's last settlement cannot add or refund either charge.
    if outcome == "settled":
        _usage_row(engine, job, agent, cost=Decimal("0.02"), charged=220)
    assert _restored_budget(engine, winner, limits).usage == restored


def test_registered_request_before_reservation_is_free_on_recovery(engine):
    job = _job(engine)
    limits = load_limits()
    budget = _restored_budget(engine, job, limits)
    _agent_row(engine, job, state="running")
    assert budget.begin(uuid.uuid4())
    with engine.begin() as c:
        winner = leases.claim_next(c, "w2", NOW + timedelta(minutes=5), 60)
    assert isinstance(winner, leases.ClaimedJob)
    resumed = _restored_budget(engine, winner, limits)
    assert (resumed.usage.calls, resumed.usage.charged_tokens) == (0, 0)


def test_a_recorded_attempt_usage_above_its_model_usage_rows_is_taken_at_the_higher_number(engine):
    """Kills `calls += max(0, attempt_calls - n)` -> `+= 0 * ...` and the same for tokens: five calls and 500 tokens
    were dispatched, only one call's row (100 tokens) was written."""
    job = _job(engine)
    rid = _agent_row(engine, job, usage={"attempt_calls": 5, "attempt_tokens": 500})
    _usage_row(engine, job, rid, cost=None, charged=100)
    usage = _restored_budget(engine, job, load_limits()).usage
    assert (usage.calls, usage.charged_tokens) == (5, 500)


def test_a_recorded_usage_below_its_rows_never_lowers_what_the_rows_show(engine):
    """The floor is one-way: the rows are the account, the agent row can only add to them."""
    job = _job(engine)
    rid = _agent_row(engine, job, usage={"attempt_calls": 1, "attempt_tokens": 50})
    for _ in range(3):
        _usage_row(engine, job, rid, cost=None, charged=100)
    usage = _restored_budget(engine, job, load_limits()).usage
    assert (usage.calls, usage.charged_tokens) == (3, 300)


def test_the_hard_stop_an_earlier_attempt_recorded_is_set_again_on_the_restored_budget(engine):
    """Kills `stopped = stopped or bool(usage.get("budget_stopped"))` -> `pass`."""
    job = _job(engine)
    rid = _agent_row(engine, job, usage={"attempt_calls": 1, "attempt_tokens": 100, "budget_stopped": True})
    _usage_row(engine, job, rid, cost=None, charged=100)
    budget = _restored_budget(engine, job, load_limits())
    assert budget.stopped and budget.exhausted
    assert budget.reserve(1) is None, "a stopped review dispatches nothing more"


def test_a_stop_recorded_on_one_of_several_rows_is_not_lost_to_a_later_row_without_it(engine):
    """`stopped or ...` accumulates over rows; a later row that did not stop must not clear it."""
    job = _job(engine)
    _agent_row(engine, job, agent_id="AGT-001", task_key="a", unit="d5:AGT-001:a", usage={"budget_stopped": True})
    _agent_row(engine, job, agent_id="AGT-002", task_key="b", unit="d5:AGT-002:b", usage={"budget_stopped": False})
    assert _restored_budget(engine, job, load_limits()).stopped


def test_no_recorded_stop_restores_an_unstopped_budget(engine):
    job = _job(engine)
    rid = _agent_row(engine, job, usage={"attempt_calls": 1, "attempt_tokens": 100, "budget_stopped": False})
    _usage_row(engine, job, rid, cost=None, charged=100)
    budget = _restored_budget(engine, job, load_limits())
    assert not budget.stopped and budget.reserve(1) is not None


def test_attempt_usage_not_the_cumulative_model_calls_is_the_floor_for_a_resumed_reviewer(engine):
    """NEW 2. A resumed reviewer shows 3 calls (2 reloaded from earlier attempts, whose rows hang off other agent rows)
    but dispatched 1 itself. Calls 3 and 300 tokens is right; falling back to model_calls would restore 5 and 500."""
    job = _job(engine)
    reviewer = _agent_row(engine, job, usage={"model_calls": 3, "charged_tokens": 300, "attempt_calls": 1, "attempt_tokens": 100})
    earlier = _agent_row(engine, job, agent_id="AGT-001", task_key="t", unit="d5:AGT-001:t", state="completed", usage={})
    _usage_row(engine, job, reviewer, cost=None, charged=100)
    _usage_row(engine, job, earlier, cost=None, charged=100)
    _usage_row(engine, job, earlier, cost=None, charged=100)
    usage = _restored_budget(engine, job, load_limits()).usage
    assert (usage.calls, usage.charged_tokens) == (3, 300)


def test_a_row_without_attempt_keys_falls_back_to_its_cumulative_usage(engine):
    """A specialist row records model_calls/charged_tokens only: that is its floor."""
    job = _job(engine)
    _agent_row(engine, job, agent_id="AGT-001", task_key="t", unit="d5:AGT-001:t", usage={"model_calls": 2, "charged_tokens": 250})
    usage = _restored_budget(engine, job, load_limits()).usage
    assert (usage.calls, usage.charged_tokens) == (2, 250)


def test_a_call_whose_usage_write_failed_is_neither_refunded_nor_dispatched_again_after_a_crash(engine):
    """The two halves together: the gateway's usage write fails (no model_usage row), the budget hard-stops, the agent row
    records what the budget held, and a restore from the database alone gives back the call, its tokens and the stop."""
    job = _job(engine)
    sink = _Sink(failures=10**6)
    gw, _ = _gateway(sink=sink)
    before = gw.new_budget()
    asyncio.run(gw.generate(CONNECTION, _request(), before, uuid.uuid4()))
    assert before.stopped and before.usage.calls == 1 and before.usage.charged_tokens > 0 and not sink.written
    # what analysis._review / orchestration write with the outcome of an attempt
    _agent_row(engine, job, usage={"model_calls": before.usage.calls, "charged_tokens": before.usage.charged_tokens,
                                   "attempt_calls": before.usage.calls, "attempt_tokens": before.usage.charged_tokens,
                                   "budget_stopped": before.stopped})
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM model_usage WHERE run_id=:r"), {"r": job.run_id}).scalar_one() == 0
    after = _restored_budget(engine, job, load_limits())
    assert after.usage.calls == before.usage.calls and after.usage.charged_tokens == before.usage.charged_tokens
    assert after.stopped and after.exhausted
