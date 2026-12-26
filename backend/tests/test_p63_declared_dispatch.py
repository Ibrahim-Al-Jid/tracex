"""The declaration paths in the plan and the stage that no other test walks (P6.3).

The happy path - a declaration planned for the policy specialist, dispatched, and summarised into one coverage record -
is already driven end to end by the declared-observation tests. What is left are the edges the patch-coverage gate named:
the plan refusing a declaration the allocation has no room for, a declared task cancelled before it starts and during its
call, a resumed attempt reloading a committed outcome instead of dispatching again, a declared task the review budget has
nothing left for, a declared task that failed, and the single skip row the cap leaves behind.

Each test drives the real planner and the real stage assembly with only the persistence, the context builder and the model
call replaced, and asserts the behaviour the branch exists for rather than that a line was reached.
"""

from __future__ import annotations

import datetime as dt
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from tests.helpers import stub_side

from tracex.agents.lead import DECLARED_REVIEWER_ID, PolicyBudget, plan_tasks
from tracex.agents.models.budget import ReviewBudget
from tracex.agents.profiles import load_profiles
from tracex.agents.runtime import R_BUDGET, AgentTask, RunModel, TaskOutcome
from tracex.agents.tasks import EvidenceItem
from tracex.core.limits import load_limits
from tracex.core.stop import StopSignal
from tracex.engine.stages import specialist as analysis
from tracex.seam import SpecialistSeam

NOW = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
LIMITS = load_limits()


def _declaration(ref: str) -> dict[str, Any]:
    """One declared policy as the producer hands it to the dispatch: no weakness, no capability, no locator."""
    return {"kind": "declared_policy", "rule_id": "declared.policy", "ref": ref, "weakness_id": None,
            "capability": None, "tool_id": None, "tool_run": None, "observation_id": None, "locator": {},
            "payload": {"ref": ref, "digest": "a" * 64}}


def _declared_task(ordinal: int = 1, calls: int = 2, tokens: int = 4000) -> AgentTask:
    return AgentTask(f"run:{DECLARED_REVIEWER_ID}:{ordinal}", DECLARED_REVIEWER_ID,
                     (EvidenceItem(ref=f"declared-policy:{ordinal}", kind="declared_policy",
                                    rule_id="declared.policy", weakness_id=None, capability_id=None,
                                    locator={}, payload={"ref": f"declared-policy:{ordinal}"}),),
                     (), calls, tokens)


# ---------- the plan ----------


def test_a_declaration_past_the_cap_is_counted_and_not_planned() -> None:
    """lead.py: a declaration the allocation has no room for is named in not_assessed, never scheduled in part."""
    policy = PolicyBudget(calls_per_declaration=2, tokens_per_declaration=4000,
                          calls_per_review=4, tokens_per_review=8000)  # room for exactly two
    plan = plan_tasks("run", "source", load_profiles(), [_declaration(f"declared-policy:{n}") for n in range(1, 5)],
                      None, {}, total_calls=12, total_tokens=24000, policy=policy)

    assert [task.task_id for task in plan.declared_tasks] == [f"run:{DECLARED_REVIEWER_ID}:1",
                                                             f"run:{DECLARED_REVIEWER_ID}:2"]
    assert plan.not_assessed == ("declared-policy:3", "declared-policy:4"), (
        "the declarations past the cap are named, in the plan's own order, and not scheduled")
    assert (plan.declared_calls, plan.declared_tokens) == (4, 8000)
    assert plan.tasks == (), "a declaration takes no share from the tool specialists"
    assert (plan.reviewer_calls, plan.reviewer_tokens) == (4, 8000), "the reviewer's third did not move"


def test_a_declaration_with_no_allocation_and_no_policy_profile_plans_nothing() -> None:
    """lead.py: no allocation, or no policy profile to give the work to, means no declared task and nothing unassessed."""
    observations = [_declaration("declared-policy:1")]
    without_policy = plan_tasks("run", "source", load_profiles(), observations, None, {},
                                total_calls=12, total_tokens=24000, policy=None)
    without_profile = plan_tasks("run", "source", {k: v for k, v in load_profiles().items()
                                                   if k != DECLARED_REVIEWER_ID}, observations, None, {},
                                 total_calls=12, total_tokens=24000,
                                 policy=PolicyBudget(2, 4000, 16, 32000))

    for plan in (without_policy, without_profile):
        assert plan.declared_tasks == () and plan.not_assessed == ()
        assert (plan.declared_calls, plan.declared_tokens) == (0, 0)


# ---------- the stage ----------


def _run(monkeypatch: Any, script: Any, *, declared: tuple[AgentTask, ...] = (), not_assessed: tuple[str, ...] = (),
         reloaded: Any = None, shares: list[tuple[int, int]] | None = None, stop: StopSignal | None = None,
         budget: ReviewBudget | None = None) -> tuple[Any, list[str], list[dict[str, Any]], list[dict[str, Any]]]:
    """Run the stage over a plan carrying only the declared work, with persistence and the model call replaced."""
    lead = SimpleNamespace(tasks=(), skips=[], reviewer_calls=2, reviewer_tokens=2000,
                           declared_tasks=declared, not_assessed=not_assessed)
    profiles = {DECLARED_REVIEWER_ID: SimpleNamespace(profile_version="v1")}
    calls: list[str] = []
    recorded: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    def build_context(*_a: Any, **_k: Any) -> Any:  # noqa: ANN401
        return SimpleNamespace(included_refs=())

    async def run_task(_profile: Any, task: Any, *_a: Any, **_k: Any) -> TaskOutcome:  # noqa: ANN401
        calls.append(task.task_id)
        return script(task)

    def record_agent_run(_engine: Any, _job: Any, _stage: Any, agent: Any, task_key: Any, _version: Any,  # noqa: ANN401
                        _budget: Any, state: Any, _now: Any, run_id: Any = None, reason: Any = None,  # noqa: ANN401
                        usage: Any = None, ended: bool = False, unit_id: Any = None) -> Any:  # noqa: ANN401
        recorded.append({"agent": agent, "state": state, "ended": ended, "unit": unit_id})
        return uuid.uuid4()

    def record_skip(_engine: Any, _job: Any, agent: Any, _version: Any, reason: Any, _now: Any) -> None:  # noqa: ANN401
        skipped.append({"agent": agent, "reason": reason})

    stub_side(monkeypatch, plan_tasks=lambda *a, **k: lead)
    monkeypatch.setattr(analysis, "load_committed", lambda *a, **k: reloaded)
    monkeypatch.setattr(analysis, "record_agent_run", record_agent_run)
    monkeypatch.setattr(analysis, "record_skip", record_skip)
    monkeypatch.setattr(analysis, "commit_outcome", lambda *a, **k: None)
    stub_side(monkeypatch, build_context=build_context)
    stub_side(monkeypatch, run_task=run_task)
    if shares is not None:
        sequence = iter(shares)
        monkeypatch.setattr(analysis, "clamped_share", lambda *a, **k: next(sequence))
    seam = SpecialistSeam(lambda _run_id, _budget: None, RunModel("fake", "m"),  # type: ignore[arg-type,return-value]
                          share_code=False, share_code_source=lambda: False)
    stage = analysis.run_specialists(
        None, SimpleNamespace(run_id=uuid.uuid4()), seam, budget or ReviewBudget(12, 24000), LIMITS,  # type: ignore[arg-type]
        reg=SimpleNamespace(capabilities={}, weaknesses={}), plan=None, snap_root=Path("."), files={}, index=None,  # type: ignore[arg-type]
        known_obs=[], now=NOW, stop=stop, profiles=profiles)  # type: ignore[arg-type]
    return stage, calls, recorded, skipped


def _completed(_task: Any) -> TaskOutcome:  # noqa: ANN401
    return TaskOutcome("completed", None, "executed", eligible=1, shown=1)


def test_a_declared_task_is_not_started_once_the_run_is_stopping(monkeypatch: Any) -> None:
    """specialist.py: a stop that landed before the declared task starts ends the loop without dispatching it."""
    stop = StopSignal()
    stop.stop()

    stage, calls, recorded, _skipped = _run(monkeypatch, _completed, declared=(_declared_task(),), stop=stop)

    assert calls == [], "a declaration is not dispatched after the run has been asked to stop"
    assert recorded == [], "nothing is recorded for a task that was never started"
    assert stage.cancelled is True
    assert stage.agents == []


def test_a_declared_task_that_was_already_finished_is_reloaded_not_dispatched(monkeypatch: Any) -> None:
    """specialist.py: a resumed attempt reloads the committed outcome, so the declaration is not assessed twice."""
    committed = TaskOutcome("completed", None, "executed", model_calls=2, charged_tokens=4000, eligible=1, shown=1)

    stage, calls, recorded, _skipped = _run(monkeypatch, _completed, declared=(_declared_task(),),
                                            reloaded=(committed, None))

    assert calls == [], "a committed declared task is reloaded, never dispatched again"
    assert recorded == [], "no agent row is opened for a task that was already committed"
    record = stage.agents[0]
    assert (record.agent_id, record.state, record.coverage) == (DECLARED_REVIEWER_ID, "completed", "executed")
    assert (record.eligible, record.reviewed, record.model_calls) == (1, 1, 2), (
        "the reloaded outcome is what the coverage record counts")


def test_a_declared_task_the_budget_has_nothing_left_for_is_recorded_as_failed(monkeypatch: Any) -> None:
    """specialist.py: a declared task clamped to zero calls makes the run partial instead of claiming an assessment."""
    stage, calls, _recorded, _skipped = _run(monkeypatch, _completed, declared=(_declared_task(),), shares=[(0, 0)])

    assert calls == [], "no model call is made for a declared task the budget has nothing left for"
    record = stage.agents[0]
    assert (record.state, record.reason, record.coverage) == ("failed", R_BUDGET, "budget_limited"), (
        "no call was attempted, so the record reads the way any starved task reads, with the budget as its reason")
    assert (record.eligible, record.reviewed) == (1, 0), "a task that never ran assessed nothing"
    assert stage.partial is True
    assert [line for line in stage.limitations if DECLARED_REVIEWER_ID in line and R_BUDGET in line], stage.limitations


def test_a_declared_task_cancelled_during_its_call_is_closed_and_stops_the_run(monkeypatch: Any) -> None:
    """specialist.py: a cancellation during the call closes the agent row, ends the loop and is not a failure."""
    stage, calls, recorded, _skipped = _run(monkeypatch, lambda _task: TaskOutcome("cancelled", None, "failed"),
                                            declared=(_declared_task(),))

    assert len(calls) == 1, "the declared task was dispatched once and then cancelled"
    assert {"agent": "", "state": "cancelled", "ended": True, "unit": None} in recorded, (
        f"the open agent row was not closed as cancelled: {recorded}")
    assert stage.cancelled is True
    assert stage.partial is False, "a cancellation is not a failure"
    assert stage.agents == [], "a cancelled task adds no coverage record"


def test_a_failed_declared_task_is_counted_as_unassessed_and_named(monkeypatch: Any) -> None:
    """specialist.py: a declared task that failed assessed nothing, and the report says so in its limitations."""
    stage, _calls, _recorded, _skipped = _run(monkeypatch, lambda _task: TaskOutcome("failed", "model_unavailable",
                                                                                    "failed", eligible=1, shown=0),
                                              declared=(_declared_task(),))

    record = stage.agents[0]
    assert (record.state, record.eligible, record.reviewed) == ("failed", 1, 0)
    assert record.reason == "model_unavailable"
    assert stage.partial is True
    assert [line for line in stage.limitations
            if DECLARED_REVIEWER_ID in line and "model_unavailable" in line and "not assessed" in line], stage.limitations


def test_the_cap_skip_is_one_row_and_the_limitation_names_count_cap_and_references(monkeypatch: Any) -> None:
    """specialist.py: what the cap left over is one skipped agent row, and the limitation names it precisely."""
    stage, _calls, _recorded, skipped = _run(monkeypatch, _completed,
                                             declared=(_declared_task(),),
                                             not_assessed=("declared-policy:8", "declared-policy:9"))

    assert skipped == [{"agent": DECLARED_REVIEWER_ID, "reason": analysis.R_POLICY_CAP}], (
        "the cap leaves one skipped agent row, however many declarations it left over")
    line = next(line for line in stage.limitations if "not assessed" in line)
    assert "2 declared statement(s)" in line, line
    assert f"({LIMITS.policy_review_calls_per_review} calls / {LIMITS.policy_review_tokens_per_review} tokens)" in line, line
    assert "declared-policy:8, declared-policy:9" in line, line
    assert [record.agent_id for record in stage.agents] == [DECLARED_REVIEWER_ID], (
        "the cap leaves no coverage record behind: only the declarations that were assessed are counted")
