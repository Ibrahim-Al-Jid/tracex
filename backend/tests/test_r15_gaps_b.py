"""R1.5 close-out, gaps M9 and M10, proved against the real gateway and the real entry point.

M9: a crash inside a real ``ModelGateway.generate`` call (the provider adapter is the only fake), then a resume.
    Two modes, because the restore handles them differently:
    * mid-flight: the adapter dies. The gateway's own handler writes an error row charged at the reservation,
      so the call is already counted through its row and the restore must NOT add the no-row presumption.
    * death before the row: the process dies while the usage row is being written. No row exists, so the
      restore MUST presume one call at the row's reserve.
    In both, the priced call that was already written to ``model_usage`` must survive, with its cost.
M10: the third-party handler path reached through ``worker.main.main``, the real start-up, then a real gateway
    call whose provider SDK logs through its own non-propagating handler.
"""
from __future__ import annotations

import io
import logging
import sys
from collections import Counter
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from sqlalchemy import text
from tests.test_d5_specialists import _proposing
from tests.test_d6_recovery import NEEDS_TOOLS, Crash, _reclaim
from tests.test_pipeline_e2e import _setup
from tests.test_r15_resume import _run

from tracex.agents.models.gateway import ModelGateway
from tracex.agents.models.providers import ProviderOutput
from tracex.agents.models.selector import ModelSelector
from tracex.agents.runtime import RunModel
from tracex.core.limits import load_limits
from tracex.core.model_connections import ModelConnection
from tracex.core.model_contracts import ModelProfile, Usage
from tracex.infrastructure.observability import logging as obslog
from tracex.modules.model_connections.usage import ModelUsageWriter, UsageScope
from tracex.seam import SpecialistSeam

KEY = "gaps-b-provider-key-5d2e81c7"  # matches no secret pattern on purpose
#: The model the request in this file names: the selector no longer picks one for a caller that names none (TX-006).
MODEL = next(iter(ModelSelector.load().profiles["openai"].models))
CONNECTION = ModelConnection("openai", "secret://test", "ready")


def _priced_selector() -> ModelSelector:
    selector = ModelSelector.load()
    openai = selector.profiles["openai"]
    priced = {name: p.model_copy(update={"input_cost_per_million_tokens": Decimal("1"),
                                         "output_cost_per_million_tokens": Decimal("2")}) for name, p in openai.models.items()}
    assert all(isinstance(p, ModelProfile) for p in priced.values())
    selector.profiles = {**selector.profiles, "openai": openai.model_copy(update={"models": priced})}
    return selector


class World:
    """One real gateway per attempt over a fake provider adapter; counts what the provider was asked."""

    def __init__(self, eng, job, mode):
        self.eng, self.job, self.mode = eng, job, mode
        self.provider_calls: Counter = Counter()
        self.crashed = False
        self.budgets: list[tuple[str, object]] = []  # (agent, usage at the moment the unit's budget was handed over)
        self.script = _proposing("uncertain")

    def seam(self) -> SpecialistSeam:
        def make(agent_run_id, budget):
            writer = ModelUsageWriter(self.eng, UsageScope(self.job.project_id, self.job.run_id, agent_run_id))
            state = {"agent": None}

            def sink(record):
                if self.mode == "death_before_row" and state["agent"] == "AGT-003" and not self.crashed:
                    self.crashed = True
                    raise Crash()  # the process dies while the usage row is being written
                writer(record)

            async def generate(key, payload, timeout):
                agent = state["agent"]
                self.provider_calls[agent] += 1
                if self.mode == "mid_flight" and agent == "AGT-003" and not self.crashed:
                    self.crashed = True
                    raise Crash()  # the process dies inside the provider call
                body = self.script(agent, payload.messages[-1].content)
                return ProviderOutput(body, Usage(input_tokens=100, output_tokens=50, total_tokens=150))

            secrets = Mock()
            secrets.get.return_value = KEY
            adapter = SimpleNamespace(id="openai", remote_token_count=True, verify=AsyncMock(),
                                      count_tokens=AsyncMock(return_value=10), generate=generate)
            gateway = ModelGateway(_priced_selector(), secrets, load_limits(), [adapter], usage_sink=sink)

            async def gen(request, rid, cancel):
                state["agent"] = request.metadata["agent"]
                self.budgets.append((state["agent"], budget.usage))
                return await gateway.generate(CONNECTION, request, budget, rid, cancel)
            return gen
        return SpecialistSeam(make, RunModel("openai", MODEL), share_code=True)


def _usage_rows(eng):
    with eng.connect() as c:
        return c.execute(text("SELECT id, agent_run_id, status, error_code, charged_tokens, cost, request_id FROM model_usage "
                              "ORDER BY created_at, id")).all()


def _agent_of(eng, agent_run_id):
    with eng.connect() as c:
        return c.execute(text("SELECT agent_id, attempt, state FROM agent_runs WHERE id=:i"), {"i": agent_run_id}).one()


def _crash_and_resume(fresh_db_url, tmp_path, mode):
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    world = World(eng, job, mode)
    seam = world.seam()
    with pytest.raises(Crash):
        _run(eng, job, store, seam)
    assert world.crashed, "the crash happened inside the gateway call"
    before = _usage_rows(eng)
    # What the ledger had already charged for a call whose usage row never landed, read before the resume, while
    # the dead attempt's reservations are still the only rows the request ids can be matched against.
    crashed_charge = _charged_at_crash(eng)
    first_budgets = len(world.budgets)
    assert _run(eng, _reclaim(eng), store, seam) == "completed"
    return eng, world, before, first_budgets, crashed_charge


def _charged_at_crash(eng) -> int:
    """What the review's account held when the worker died, read from the budget row itself."""
    with eng.connect() as c:
        return int(c.execute(text("SELECT charged_tokens FROM review_budgets")).scalar_one())


def _by_agent(eng, rows):
    return [(_agent_of(eng, r.agent_run_id).agent_id, r) for r in rows]


@NEEDS_TOOLS
def test_m9_a_crash_inside_the_provider_call_is_counted_once_through_its_row_and_the_priced_call_survives(fresh_db_url, tmp_path):
    """Mid-flight mode. Fails if the restore's `int(r.n) == 0` guard is removed (the crashed call is then charged twice:
    once through its error row, once as a presumed call), if the model_usage totals are not restored (the priced
    specialist call is lost), or if the gateway stops writing the row for a call that died."""
    eng, world, before, first, _dead = _crash_and_resume(fresh_db_url, tmp_path, "mid_flight")
    limits = load_limits()
    pre = _by_agent(eng, before)
    assert [a for a, _ in pre] == ["AGT-001", "AGT-003"], pre
    spec, dead = pre[0][1], pre[1][1]
    assert spec.status == "completed" and spec.cost is not None and spec.cost > 0, "a priced call is in model_usage"
    assert dead.status == "error" and dead.charged_tokens > 0, "the dead call left a row charged at its reservation"
    # the second attempt's reviewer was handed a budget that holds exactly the two calls and their charge
    resumed = [u for a, u in world.budgets[first:] if a == "AGT-003"][0]
    assert resumed.calls == 2, "specialist call + the dead call, not three (that would charge the dead call twice)"
    assert resumed.charged_tokens == spec.charged_tokens + dead.charged_tokens
    assert resumed.cost == spec.cost, "the priced call's cost is carried across the crash; the unpriced dead call adds none"
    # the rows written before the crash are untouched, and the retry of the reviewer wrote one more row
    after = _usage_rows(eng)
    assert [tuple(r) for r in after[:2]] == [tuple(r) for r in before], "nothing already recorded was rewritten or removed"
    later = _by_agent(eng, after[2:])
    assert later and all(a == "AGT-003" and r.status == "completed" for a, r in later), "the resumed reviewer's own calls"
    assert len({str(r.request_id) for r in after[2:]}) == len(later), "each resumed request was charged once"
    assert world.provider_calls["AGT-001"] == 1, "the specialist call was not made a second time"
    assert world.provider_calls["AGT-003"] == 1 + len(later), "one dead call, then one provider call per resumed row"
    assert sum(r.charged_tokens for r in after) <= limits.total_tokens_per_review
    assert len(after) <= limits.model_calls_per_review


@NEEDS_TOOLS
def test_m9_a_process_death_before_the_usage_row_is_presumed_one_call_and_the_priced_call_survives(fresh_db_url, tmp_path):
    """Death-before-row mode. The reviewer's call was dispatched, so the ledger charged it before the process died, and
    the resumed account keeps that charge instead of restoring from the usage rows, which never received a row for it.
    Fails if the resume refunds the dead call, charges it a second time, or presumes the agent's reserve on top."""
    eng, world, before, first, crashed_charge = _crash_and_resume(fresh_db_url, tmp_path, "death_before_row")
    pre = _by_agent(eng, before)
    assert [a for a, _ in pre] == ["AGT-001"], "no row exists for the call that died: " + repr(pre)
    spec = pre[0][1]
    assert spec.cost is not None and spec.cost > 0
    resumed = [u for a, u in world.budgets[first:] if a == "AGT-003"][0]
    assert resumed.calls == 2, "the specialist's call plus the one the dead worker made"
    # The dead call is charged, and charged once: the resumed account is exactly the account the ledger held when the
    # worker died, read from the budget row before the resume. A refund would drop to the specialist's 150 alone, a
    # second charge of the dead call would add its reservation again, and presuming the agent's 2000-token reserve on
    # top of a charge the ledger already made would add that instead.
    assert crashed_charge > spec.charged_tokens, (crashed_charge, spec.charged_tokens)
    assert resumed.charged_tokens == crashed_charge, (resumed.charged_tokens, crashed_charge)
    # The priced call written before the crash survives, and the ledger also carries the cost of the call that died:
    # its charge stays, so the resumed account reports at least what the usage rows hold and never less.
    assert resumed.cost is not None and resumed.cost >= spec.cost, (resumed.cost, spec.cost)
    after = _usage_rows(eng)
    assert [tuple(r) for r in after[:1]] == [tuple(r) for r in before]
    assert world.provider_calls["AGT-001"] == 1


# --- M10 -----------------------------------------------------------------------------------------------------------

def test_m10_the_worker_start_up_scrubs_a_third_party_logger_that_keeps_its_own_handler_during_a_real_gateway_call(monkeypatch, tmp_path):
    """Runs the real ``worker.main.main`` (its own configure_logging, not a stub), and inside its loop a real gateway
    call whose provider SDK logs the key and the prompt through a logger with its own handler that never propagates.
    Fails if the worker's ``configure_logging`` call is removed, if configure_logging stops installing the scrubbing
    record factory, or if the gateway stops protecting the key and prompt: the sink then holds the raw values."""
    import asyncio  # noqa: PLC0415
    import uuid  # noqa: PLC0415

    from tracex.agents.models.budget import ReviewBudget  # noqa: PLC0415
    from tracex.core.model_contracts import GenerationRequest
    from tracex.core.settings import get_settings  # noqa: PLC0415
    from tracex.worker import main as worker_main  # noqa: PLC0415

    prompt = "Judge this handler: app.get('/admin', (q, r) => r.send(process.env.GAPS_B_PROMPT_CANARY_4417))"
    sink = io.StringIO()
    vendor = logging.getLogger("vendor.sdk.gaps_b")
    handler = logging.StreamHandler(sink)  # the library's own handler: the root handler never sees its records
    vendor.addHandler(handler)
    vendor.propagate = False
    vendor.setLevel(logging.INFO)

    root = logging.getLogger()
    saved = (root.handlers[:], root.level, logging.getLogRecordFactory(), obslog._installed, sys.excepthook)
    monkeypatch.setattr(obslog, "_installed", False)
    monkeypatch.setattr(worker_main, "make_engine", lambda *a, **k: object())
    monkeypatch.setattr(worker_main, "build_store", lambda *a, **k: object())
    monkeypatch.setenv("TRACEX_OBJECT_STORE_DIR", str(tmp_path))
    monkeypatch.setenv("TRACEX_SESSION_SECRET", "x" * 40)
    monkeypatch.setenv("TRACEX_ANALYZER_TOOL_ROOT", str(tmp_path))
    get_settings.cache_clear()

    async def generate(key, payload, timeout):
        vendor.info("calling provider with key %s and prompt %s", key, payload.messages[-1].content)
        vendor.info(f"fstring variant {key}")
        return ProviderOutput("fine", Usage(input_tokens=10, output_tokens=5, total_tokens=15))

    secrets = Mock()
    secrets.get.return_value = KEY
    adapter = SimpleNamespace(id="openai", remote_token_count=True, verify=AsyncMock(), count_tokens=AsyncMock(return_value=10),
                              generate=generate)
    gateway = ModelGateway(ModelSelector.load(), secrets, load_limits(), [adapter])
    seen: dict = {}

    def one_real_run(*a, **k):
        request = GenerationRequest.model_validate({"provider": "openai", "model": MODEL, "messages": [
            {"role": "system", "content": "You judge findings."}, {"role": "user", "content": prompt}], "max_output_tokens": 16})
        seen["response"] = asyncio.run(gateway.generate(CONNECTION, request, ReviewBudget(12, 24_000), uuid.uuid4()))
        raise SystemExit

    monkeypatch.setattr(worker_main, "run_once", one_real_run)
    try:
        with pytest.raises(SystemExit):
            worker_main.main()
    finally:
        vendor.removeHandler(handler)
        root.handlers[:], root.level = saved[0], saved[1]
        logging.setLogRecordFactory(saved[2])
        sys.excepthook = saved[4]
        get_settings.cache_clear()
    out = sink.getvalue()
    assert seen["response"].status == "completed"
    assert "calling provider" in out and "fstring variant" in out, "the vendor handler did receive the records"
    assert KEY not in out and "GAPS_B_PROMPT_CANARY_4417" not in out and "/admin" not in out, out
