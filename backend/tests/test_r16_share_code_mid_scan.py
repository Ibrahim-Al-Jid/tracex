"""D7: turning code sharing off in the middle of a scan stops source going to the model for the tasks that remain.

The task loop is run for real (budget shares, the per-task context build, the dispatch). Only what it plans, what it
persists and what the model returns are replaced, so the question under test is the one asked before each task:
"may source be sent now?". The setting is flipped from inside the first task's dispatch, which is where a user's
change would land in a scan that is already running.
"""

from __future__ import annotations

import datetime as dt
import uuid
from pathlib import Path
from types import SimpleNamespace

from tracex.agents.models.budget import ReviewBudget
from tracex.agents.runtime import AgentTask, RunModel, TaskOutcome
from tracex.core.limits import load_limits
from tracex.engine.stages import specialist as analysis
from tracex.seam import SpecialistSeam

from tests.helpers import stub_side

NOW = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
LIMITS = load_limits()


def _run(monkeypatch, *, flip_after_first: bool, source_raises: bool = False) -> list[bool]:
    """Run three specialist tasks and return what the context builder was told for each: was sharing on?"""
    state = {"on": True}
    asked: list[bool] = []
    tasks = [AgentTask(f"t{i}", f"AGT-00{i}", (), (), 4, 4000) for i in (1, 2, 3)]
    lead = SimpleNamespace(tasks=tasks, skips=[], reviewer_calls=2, reviewer_tokens=2000,
                            declared_tasks=(), not_assessed=())
    profiles = {t.agent_id: SimpleNamespace(profile_version="v1") for t in tasks}

    def build_context(*_a, share_code: bool, **_k):  # noqa: ANN002, ANN003
        asked.append(share_code)
        return SimpleNamespace(included_refs=())

    async def run_task(*_a, **_k):  # noqa: ANN002, ANN003
        if flip_after_first:
            state["on"] = False  # the account turns code sharing off while the first task is with the model
        return TaskOutcome("completed", None, "executed")

    def source() -> bool:
        if source_raises:
            raise RuntimeError("database went away")
        return state["on"]

    stub_side(monkeypatch, plan_tasks=lambda *a, **k: lead)
    monkeypatch.setattr(analysis, "load_committed", lambda *a, **k: None)
    monkeypatch.setattr(analysis, "record_agent_run", lambda *a, **k: uuid.uuid4())
    monkeypatch.setattr(analysis, "commit_outcome", lambda *a, **k: None)
    stub_side(monkeypatch, build_context=build_context)
    stub_side(monkeypatch, run_task=run_task)
    seam = SpecialistSeam(lambda _run_id, _budget: None, RunModel("fake", "m"),  # type: ignore[arg-type,return-value]
                          share_code=True, share_code_source=source)
    job = SimpleNamespace(run_id=uuid.uuid4())
    analysis.run_specialists(None, job, seam, ReviewBudget(12, 24000), LIMITS,  # type: ignore[arg-type]
                             reg=SimpleNamespace(capabilities={}, weaknesses={}), plan=None, snap_root=Path("."),  # type: ignore[arg-type]
                             files={}, index=None, known_obs=[], now=NOW, stop=None, profiles=profiles)  # type: ignore[arg-type]
    return asked


def test_with_sharing_left_on_every_task_is_built_with_source_allowed(monkeypatch):
    assert _run(monkeypatch, flip_after_first=False) == [True, True, True]


def test_turning_sharing_off_during_the_first_task_stops_source_for_the_two_that_remain(monkeypatch):
    """Mutation: build each context from the value read when the seam was built -> [True, True, True]."""
    assert _run(monkeypatch, flip_after_first=True) == [True, False, False]


def test_a_setting_that_cannot_be_read_sends_no_source_to_any_task(monkeypatch):
    assert _run(monkeypatch, flip_after_first=False, source_raises=True) == [False, False, False]
