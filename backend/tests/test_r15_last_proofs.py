"""R1.5 last proof gaps: the restored cost, and a stop between two specialist tasks.

Every test names the single change that makes it fail."""
from __future__ import annotations

from collections import Counter
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import text
from tests.test_d5_specialists import _interp
from tests.test_d6_recovery import NEEDS_OSV_TOOLS, NEEDS_TOOLS, Crash, _reclaim
from tests.test_pipeline_e2e import _setup
from tests.test_r15_closeout import _agent_rows, _count, _seam, _stop_after
from tests.test_r15_proofs import _dead_row, _job
from tests.test_r15_resume import _run

from tracex.core.limits import load_limits
from tracex.engine.run import _restored_budget

REPO = Path(__file__).resolve().parents[2]
DEP_POSITIVE = REPO / "catalog" / "checks" / "CAP-WK-002-npm-lockfile" / "fixtures" / "positive"
CFG_POSITIVE = REPO / "catalog" / "checks" / "CAP-WK-001-express-session" / "fixtures" / "positive"


def _both(tmp_path: Path) -> Path:
    """The configuration fixture (AGT-001 has a rule observation to read) and the vulnerable-lockfile fixture (AGT-002,
    through the real osv-scanner) in one tree: two specialist tasks are planned and both would run."""
    out = tmp_path / "both"
    out.mkdir()
    for src in (CFG_POSITIVE, DEP_POSITIVE):
        for f in src.iterdir():
            (out / f.name).write_bytes(f.read_bytes())
    return out


# --- 1. the restored budget includes the cost -------------------------------------------------------------------

def _usage_row(engine, job, agent_run_id, *, cost, charged=100):
    with engine.begin() as c:
        c.execute(text("INSERT INTO model_usage(project_id,run_id,agent_run_id,provider,model,status,tokens_in,tokens_out,"
                       "charged_tokens,cost,duration_ms,request_id) VALUES (:p,:r,:a,'openai','m','completed',10,5,:t,:c,1,"
                       "gen_random_uuid()::text)"),
                  {"p": job.project_id, "r": job.run_id, "a": agent_run_id, "t": charged, "c": cost})


def _agent_run_id(engine, job):
    with engine.connect() as c:
        return c.execute(text("SELECT id FROM agent_runs WHERE run_id=:r"), {"r": job.run_id}).scalar_one()


def test_the_restored_budget_carries_the_cost_of_the_calls_an_earlier_attempt_made(engine):
    """Fails if _restored_budget stops passing the summed cost and the costed-call count to budget.restore: the
    restored usage then reports no cost at all, as if the earlier attempt's priced calls had been free."""
    job = _job(engine)
    _dead_row(engine, job, state="failed", usage={"attempt_calls": 3, "attempt_tokens": 300})
    rid = _agent_run_id(engine, job)
    _usage_row(engine, job, rid, cost=Decimal("0.1234"))
    _usage_row(engine, job, rid, cost=Decimal("0.0500"))
    _usage_row(engine, job, rid, cost=None)
    usage = _restored_budget(engine, job, load_limits()).usage
    assert usage.cost == Decimal("0.1734"), "the two priced calls are summed; the unpriced one adds nothing"
    assert usage.calls == 3 and usage.charged_tokens == 300


def test_a_restore_where_no_call_was_priced_reports_no_cost_rather_than_zero(engine):
    """'Not priced' is not 'free': with only unpriced rows the restored cost stays None."""
    job = _job(engine)
    _dead_row(engine, job, state="failed", usage={"attempt_calls": 1, "attempt_tokens": 100})
    _usage_row(engine, job, _agent_run_id(engine, job), cost=None)
    assert _restored_budget(engine, job, load_limits()).usage.cost is None


def _assert_agt002_would_have_run(eng):
    """Precondition of every "AGT-002 was not dispatched" proof: the real osv-scanner ran and produced the observations
    that make the lead plan an AGT-002 task. Without them `calls["AGT-002"] == 0` holds with no stop at all."""
    with eng.connect() as c:
        n = c.execute(text("SELECT count(*) FROM observations o JOIN tool_runs t ON t.id=o.tool_run_id "
                           "WHERE t.tool_id='osv-scanner'")).scalar_one()
    assert n >= 1, "osv-scanner produced no observation, so AGT-002 was never going to be planned"


# --- 2. a stop request between two specialist tasks -------------------------------------------------------------

@NEEDS_OSV_TOOLS
def test_a_stop_between_two_specialist_tasks_stops_the_second_and_leaves_the_run_cancelled_with_no_report(
        fresh_db_url, tmp_path, monkeypatch):
    """Mutation: remove the ``if cancelled or should_stop():`` check in analysis.run_specialists: AGT-002 is dispatched."""
    eng, w, store, job = _setup(fresh_db_url, tmp_path, _both(tmp_path))
    calls: Counter = Counter()
    stop = _stop_after(1)  # the check before AGT-001 passes, the one before AGT-002 sees the stop
    assert _run(eng, job, store, _seam(_interp, calls, after_call=stop.dispatched), stop=stop) == "cancelled"
    assert calls["AGT-001"] == 1 and calls["AGT-002"] == 0, dict(calls)
    _assert_agt002_would_have_run(eng)
    assert calls["AGT-003"] == 0, "the reviewer never ran either"
    rows = [r for r in _agent_rows(eng) if r.agent_id in ("AGT-001", "AGT-002")]
    assert [(r.agent_id, r.state) for r in rows if r.state != "skipped"] == [("AGT-001", "completed")]
    assert _count(eng, "reports") == 0
    # the stop is visible to the loops only (the run row is untouched), so the pipeline's own answer is the proof


@NEEDS_OSV_TOOLS
def test_a_real_stop_request_made_during_the_first_task_stops_the_second_task(fresh_db_url, tmp_path):
    """The same proof with the stop written to the run row while AGT-001's call is in flight, not faked."""
    eng, w, store, job = _setup(fresh_db_url, tmp_path, _both(tmp_path))
    calls: Counter = Counter()
    base = _seam(_interp, calls)
    make = base.generate_for

    def wrapped(rid, budget):
        inner = make(rid, budget)

        async def gen(request, rid2, cancel):
            out = await inner(request, rid2, cancel)
            if request.metadata["agent"] == "AGT-001":
                with eng.begin() as c:
                    c.execute(text("UPDATE review_runs SET state='cancelled', ended_at=now()"))
            return out
        return gen

    seam = type(base)(wrapped, base.model, share_code=True)
    assert _run(eng, job, store, seam) == "cancelled"
    assert calls["AGT-001"] == 1 and calls["AGT-002"] == 0 and calls["AGT-003"] == 0, dict(calls)
    _assert_agt002_would_have_run(eng)
    assert _count(eng, "reports") == 0


# --- 1b. the same, through a real crash and resume -------------------------------------------------------

from unittest.mock import AsyncMock  # noqa: E402

from tests.test_d5_specialists import _proposing  # noqa: E402
from tests.test_model_usage import CONNECTION, _gateway  # noqa: E402

from tracex.agents.models.providers import ProviderOutput  # noqa: E402
from tracex.agents.models.selector import ModelSelector, ProviderProfile  # noqa: E402
from tracex.agents.runtime import RunModel  # noqa: E402
from tracex.core.model_contracts import ModelProfile, Usage  # noqa: E402
from tracex.modules.model_connections.usage import ModelUsageWriter, UsageScope  # noqa: E402
from tracex.seam import SpecialistSeam  # noqa: E402

PRICED = ModelSelector({"openai": ProviderProfile(models={"gpt-5.4-mini": ModelProfile(
    max_output_tokens=2048, timeout_seconds=30, allow_temperature=False,
    input_cost_per_million_tokens=Decimal("100"), output_cost_per_million_tokens=Decimal("400"))})})


def _gateway_seam(eng, job, script, *, crash_agent=None, mode="provider", crashed=None, observed=None):
    """A seam whose every call goes through the real ModelGateway, writing real model_usage rows.

    The first call of ``crash_agent`` dies as the worker would. mode "provider": the adapter raises ``Crash`` while the
    provider call is in flight (the gateway notes the dispatched call and writes its row before the crash leaves).
    mode "row_write": the provider answers, then the process dies while the call's usage row is being written, so no
    row exists. ``observed`` receives the budget's usage the moment each agent's first call of this attempt starts."""
    def make(rid, budget):
        writer = ModelUsageWriter(eng, UsageScope(job.project_id, job.run_id, rid))
        state = {"die": False}

        def sink(record):
            if state["die"]:
                raise Crash()
            writer(record)
        gw, adapter = _gateway(selector=PRICED, sink=sink, count_tokens=AsyncMock(return_value=1000))

        async def gen(request, rid2, cancel):
            agent = request.metadata["agent"]
            if observed is not None and agent not in observed:
                observed[agent] = budget.usage
            out = ProviderOutput(script(agent, request.messages[-1].content),
                                 Usage(input_tokens=1000, output_tokens=500, total_tokens=1500))
            adapter.generate = AsyncMock(return_value=out)
            if agent == crash_agent and not crashed:
                crashed.append(agent)
                if mode == "provider":
                    adapter.generate = AsyncMock(side_effect=Crash())
                else:
                    state["die"] = True
            # The request keeps the model the seam named. It used to be stripped to None, which worked only because the
            # selector picked PRICED's single model for it; since TX-006 the selector refuses that, and a stripped
            # request answers invalid_request before any provider call, so the crash this seam scripts never happens.
            req = request.model_copy(update={"provider": "openai"})
            return await gw.generate(CONNECTION, req, budget, rid2, cancel)
        return gen
    return SpecialistSeam(make, RunModel("openai", "gpt-5.4-mini"), share_code=True)


def _usage_totals(eng):
    with eng.connect() as c:
        r = c.execute(text("SELECT count(*), COALESCE(sum(charged_tokens),0), sum(cost), count(cost) FROM model_usage")).one()
    return int(r[0]), int(r[1]), r[2]


def _crash_then_resume(fresh_db_url, tmp_path, mode):
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    crashed: list[str] = []
    with pytest.raises(Crash):
        _run(eng, job, store, _gateway_seam(eng, job, _proposing("uncertain"), crash_agent="AGT-003", mode=mode, crashed=crashed))
    assert crashed == ["AGT-003"]
    before = _usage_totals(eng)
    with eng.connect() as c:
        assert c.execute(text("SELECT state FROM agent_runs WHERE agent_id='AGT-003'")).scalar_one() == "running", \
            "the reviewer's row was left open by the dead worker"
        dead_rows = c.execute(text("SELECT count(*), COALESCE(sum(m.charged_tokens),0) FROM model_usage m JOIN agent_runs a "
                                   "ON a.id=m.agent_run_id WHERE a.agent_id='AGT-003'")).one()
    observed: dict = {}
    seam = _gateway_seam(eng, job, _proposing("uncertain"), observed=observed)
    assert _run(eng, _reclaim(eng), store, seam) == "completed"
    return before, (int(dead_rows[0]), int(dead_rows[1])), observed["AGT-003"]


@NEEDS_TOOLS
def test_a_crash_then_resume_restores_the_cost_of_the_priced_call_made_before_the_crash(fresh_db_url, tmp_path):
    """Fails if _restored_budget stops passing the summed cost and costed-call count to budget.restore: the resumed
    budget then reports no cost although the specialist's priced call (real gateway, real model_usage row) is stored."""
    (rows, tokens, cost), _dead, first = _crash_then_resume(fresh_db_url, tmp_path, "row_write")
    assert rows >= 1 and cost is not None and cost > 0, "the specialist's priced call was written before the crash"
    # The resumed budget carries the cost the review was charged, and it is never less than what the usage rows
    # hold. It can be more: a call that went out before the crash stays charged, because the provider may have
    # billed it, and only a reservation settled into the ledger says otherwise. Restoring from the usage rows
    # alone refunded that call, which is the behaviour this now guards against.
    assert first.cost is not None and first.cost >= cost, \
        "the restored budget carries the cost the earlier attempt incurred, and the crashed call stays charged"
