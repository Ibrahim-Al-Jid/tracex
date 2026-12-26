"""The two limit paths in the specialist stage that nothing else walks: a task the one budget has nothing left for, and
a task cancelled while its call was in flight.

Both are control flow inside ``run_specialists`` and both are cheap to reach with the harness the sharing tests already
use: the real loop, the real budget shares, the real per-agent record and the real stage assembly, with only the planner,
the persistence, the context builder and the model call replaced. What each test asserts is the behaviour the branch
exists for - a starved task makes the run partial without failing the stage, and a cancelled task is closed as
cancelled, stops the loop and is not reported as a failure.
"""

from __future__ import annotations

import datetime as dt
import uuid
from pathlib import Path
from types import SimpleNamespace

from tracex.agents.models.budget import ReviewBudget
from tracex.agents.runtime import R_BUDGET, AgentTask, RunModel, TaskOutcome
from tracex.core.limits import load_limits
from tracex.core.stop import StopSignal
from tracex.engine.stages import specialist as analysis
from tracex.seam import SpecialistSeam

from tests.helpers import stub_side

NOW = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
LIMITS = load_limits()
TASKS = [AgentTask("t1", "AGT-001", (), (), 4, 4000), AgentTask("t2", "AGT-002", (), (), 4, 4000)]


def _run(monkeypatch, script, *, shares=None, stop=None):
    """Run the stage over two tasks. ``script`` answers each call; ``shares`` can starve one of them."""
    lead = SimpleNamespace(tasks=TASKS, skips=[], reviewer_calls=2, reviewer_tokens=2000,
                            declared_tasks=(), not_assessed=())
    profiles = {task.agent_id: SimpleNamespace(profile_version="v1") for task in TASKS}
    calls: list[str] = []
    recorded: list[dict[str, object]] = []

    def build_context(*_a, **_k):  # noqa: ANN002, ANN003
        return SimpleNamespace(included_refs=())

    async def run_task(_profile, task, *_a, **_k):  # noqa: ANN001, ANN002, ANN003
        calls.append(task.agent_id)
        return script(task)

    def record_agent_run(
        _engine,
        _job,
        _stage,
        agent,
        _task_key,
        _version,
        _budget,
        state,
        _now,
        run_id=None,
        reason=None,
        usage=None,
        ended=False,
        unit_id=None,
    ):  # noqa: ANN001, ANN003
        recorded.append({"agent": agent, "state": state, "ended": ended})
        return uuid.uuid4()

    stub_side(monkeypatch, plan_tasks=lambda *a, **k: lead)
    monkeypatch.setattr(analysis, "load_committed", lambda *a, **k: None)
    monkeypatch.setattr(analysis, "record_agent_run", record_agent_run)
    monkeypatch.setattr(analysis, "commit_outcome", lambda *a, **k: None)
    stub_side(monkeypatch, build_context=build_context)
    stub_side(monkeypatch, run_task=run_task)
    if shares is not None:
        real = analysis.clamped_share
        sequence = iter(shares)
        monkeypatch.setattr(analysis, "clamped_share", lambda *a, **k: next(sequence, real(*a, **k)))
    seam = SpecialistSeam(
        lambda _run_id, _budget: None,
        RunModel("fake", "m"),  # type: ignore[arg-type,return-value]
        share_code=True,
        share_code_source=lambda: True,
    )
    job = SimpleNamespace(run_id=uuid.uuid4())
    stage = analysis.run_specialists(
        None,
        job,
        seam,
        ReviewBudget(12, 24000),
        LIMITS,  # type: ignore[arg-type]
        reg=SimpleNamespace(capabilities={}, weaknesses={}),  # type: ignore[arg-type]
        plan=None,
        snap_root=Path("."),
        files={},
        index=None,
        known_obs=[],  # type: ignore[arg-type]
        now=NOW,
        stop=stop,
        profiles=profiles,
    )  # type: ignore[arg-type]
    return stage, calls, recorded


def _completed(_task):
    return TaskOutcome("completed", None, "executed", eligible=1, shown=1)


def test_a_starved_task_makes_the_run_partial_without_failing_the_stage(monkeypatch):
    """specialist.py:225 and :240 - no call is made, the agent record says why, and the stage is partial, not failed."""
    stage, calls, _recorded = _run(monkeypatch, _completed, shares=[(4, 4000), (0, 0)])

    assert calls == ["AGT-001"], "no model call is made for the task the budget has nothing left for"
    starved = {record.agent_id: record for record in stage.agents}["AGT-002"]
    assert (starved.state, starved.reason, starved.coverage) == ("failed", R_BUDGET, "budget_limited")
    assert [line for line in stage.limitations if "AGT-002" in line and R_BUDGET in line], stage.limitations
    assert stage.partial is True, "a task that never ran leaves the run partial"
    assert stage.stage_state == "completed", "the stage did not fail: the review is partial, not broken"
    assert stage.stage_reason is None


def test_a_task_cancelled_mid_call_is_closed_as_cancelled_and_stops_the_loop(monkeypatch):
    """specialist.py:230-232 - the cancelled outcome closes the agent run, stops the loop, and is not a failure."""
    stop = StopSignal()

    def script(task):
        if task.agent_id == "AGT-002":
            stop.stop()
            return TaskOutcome("cancelled", None, "failed")
        return _completed(task)

    stage, calls, recorded = _run(monkeypatch, script, stop=stop)

    assert calls == ["AGT-001", "AGT-002"], "the cancelled task was dispatched and then stopped the loop"
    assert {"agent": "", "state": "cancelled", "ended": True} in recorded, (
        f"the cancelled agent run was not closed as cancelled: {recorded}"
    )
    assert [record.agent_id for record in stage.agents] == ["AGT-001"], (
        "a cancelled task is not an agent record: the loop breaks before the record is appended"
    )
    assert stage.cancelled is True
    assert stage.partial is False, "a cancellation is not a failure, so it does not make the run partial"
