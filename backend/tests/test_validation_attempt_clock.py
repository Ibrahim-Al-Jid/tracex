"""A reviewer's agent rows are stamped with the attempt clock, not with the run's start (ERR-16).

``agent_runs.started_at`` and ``updated_at`` said when the attempt began, because the validation stage passed the run's
``now`` into both ``record_agent_run`` calls. A reviewer that runs minutes into a review was therefore recorded as having
run in its first second, and a reader of the activity table could not tell a slow review from a fast one. The driver
already carries the attempt clock and hands it to the static stage; these tests pin that the validation stage takes it
and uses it at both call sites.

No database and no model: the rows are captured where they are written, which is the only thing this change decides.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from tracex.agents.lead import BudgetShares, LeadPlan
from tracex.agents.models.budget import ReviewBudget
from tracex.agents.profiles import load_profiles
from tracex.core.limits import load_limits
from tracex.deterministic.adjudicate import validation as policy
from tracex.deterministic.catalog import load_registry
from tracex.engine.stages import specialist as specialist_stage
from tracex.engine.stages import validation as stage
from tracex.modules.findings.identity import Cluster

from tests.helpers import stub_side

ROOT = Path(__file__).resolve().parents[2]

NOW = datetime(2026, 12, 19, 15, 0, tzinfo=UTC)
LATER = NOW + timedelta(minutes=7, seconds=30)


class _Clock:
    """An attempt clock that has already moved on from the run's start."""

    def __init__(self, at: datetime) -> None:
        self.at = at
        self.reads = 0

    def __call__(self) -> datetime:
        self.reads += 1
        return self.at


class _Job:
    """The one attribute the reviewer loop reads off a claimed job."""

    run_id = uuid.uuid4()


class _Seam:
    """What the reviewer asks a seam for, and nothing else."""

    def sharing_now(self) -> bool:
        return False

    model = object()

    def generate_for(self, _run_id, _budget):  # noqa: ANN001, ANN201 - a callable the stage never calls here
        def generate() -> None:
            return None

        return generate


class _Outcome:
    """A reviewer unit that ended without a verdict, so the loop moves on after one row pair."""

    state = "failed"
    reason = "model_unavailable"
    reviewer = None
    model_calls = 0
    charged_tokens = 0


def _candidate() -> tuple[Cluster, policy.Subject]:
    observation = {"kind": "agent_candidate", "rule_id": "agent.source-reviewer", "weakness_id": "WK-014",
                   "locator": {"path": "app.js", "start_line": 1, "end_line": 1},
                   "payload": {"claim": "session cookie is not httpOnly"}, "capability": None, "tool_id": None}
    cluster = Cluster("WK-014", "app.js", 1, 1, [observation])
    subject = policy.Subject("WK-014", (observation,), {"app.js": 10}, frozenset({"app.js"}),
                             frozenset({"agent.source-reviewer"}))
    return cluster, subject


def _review(monkeypatch, clock):  # type: ignore[no-untyped-def]
    """Drive ``_review`` to its two row writes and return what they were given as ``now``."""
    written: list[datetime] = []

    def record(engine, job, stage_id, agent, task_key, version, budget, state, now, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003, ANN202
        written.append(now)
        return uuid.uuid4()

    async def watched(*_args, **_kwargs):  # noqa: ANN002, ANN003, ANN202
        return _Outcome()

    monkeypatch.setattr(stage, "record_agent_run", record)
    monkeypatch.setattr(stage, "record_skip", lambda *a, **k: None)
    monkeypatch.setattr(stage, "load_committed", lambda *a, **k: None)
    monkeypatch.setattr(stage, "commit_outcome", lambda *a, **k: None)
    stub_side(monkeypatch, build_context=lambda *a, **k: object())
    monkeypatch.setattr(stage, "_watched_run", watched)
    monkeypatch.setattr(stage, "clamped_share", lambda *_a: (4, 1000))
    monkeypatch.setattr(stage, "per_call", lambda _budget: 100)

    cluster, subject = _candidate()
    first = {cluster.fingerprint: policy.evaluate(subject)}
    shares = BudgetShares(pool_calls=8, pool_tokens=4000, tasks_left=0, reviewer_calls=4, reviewer_tokens=2000)
    stage._review(None, _Job(), _Seam(), ReviewBudget(12, 4000), load_profiles(), load_registry(ROOT), ROOT, {}, None,
                  load_limits(), NOW, None, [cluster], {cluster.fingerprint: subject}, first, shares, False, clock)
    return written


def test_both_reviewer_rows_carry_the_attempt_clock(monkeypatch) -> None:
    clock = _Clock(LATER)
    written = _review(monkeypatch, clock)
    assert len(written) == 2, "the reviewer writes its opening row and its closing row"
    assert written == [LATER, LATER]
    assert NOW not in written, "the run's start is what the rows used to carry"
    assert clock.reads == 2


def test_the_validation_stage_hands_its_clock_to_the_reviewer(monkeypatch) -> None:
    """The clock the driver passes reaches the reviewer loop; without this the fix above is unreachable."""
    seen: list[object] = []

    def review(*_args, **kwargs):  # noqa: ANN002, ANN003, ANN202
        seen.append(kwargs.get("clock", _args[-1] if _args else None))
        return {}, [], [], False, False

    monkeypatch.setattr(stage, "_review", review)
    clock = _Clock(LATER)
    spec = specialist_stage.SpecialistStage(
        lead=LeadPlan((), (), 0, 0), shares=BudgetShares(pool_calls=8, pool_tokens=4000, tasks_left=0,
                                                        reviewer_calls=4, reviewer_tokens=2000),
        agents=[], limitations=[], agent_obs=[], notes_by_ref={}, partial=False, cancelled=False,
        stage_state="completed", stage_reason=None)
    stage.validate(None, None, _Seam(), ReviewBudget(12, 4000), None, spec, reg=None, snap_root=None, files={},
                   index=None, known_obs=[], now=NOW, stop=None, eligible_paths=frozenset(), clock=clock)
    assert seen and seen[0] is clock


def test_without_a_clock_the_stage_still_stamps_the_run_start(monkeypatch, tmp_path) -> None:
    """A caller that passes no clock keeps the old behaviour rather than crashing or writing no time at all."""
    written: list[datetime] = []

    def record(engine, job, stage_id, agent, task_key, version, budget, state, now, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003, ANN202
        written.append(now)
        return uuid.uuid4()

    async def watched(*_args, **_kwargs):  # noqa: ANN002, ANN003, ANN202
        return _Outcome()

    monkeypatch.setattr(stage, "record_agent_run", record)
    monkeypatch.setattr(stage, "record_skip", lambda *a, **k: None)
    monkeypatch.setattr(stage, "load_committed", lambda *a, **k: None)
    monkeypatch.setattr(stage, "commit_outcome", lambda *a, **k: None)
    stub_side(monkeypatch, build_context=lambda *a, **k: object())
    monkeypatch.setattr(stage, "_watched_run", watched)
    monkeypatch.setattr(stage, "clamped_share", lambda *_a: (4, 1000))
    monkeypatch.setattr(stage, "per_call", lambda _budget: 100)
    (tmp_path / "app.js").write_text("\n".join(f"const line{i} = {i};" for i in range(1, 11)) + "\n")
    spec = specialist_stage.SpecialistStage(
        lead=LeadPlan((), (), 0, 0), shares=BudgetShares(pool_calls=8, pool_tokens=4000, tasks_left=0,
                                                        reviewer_calls=4, reviewer_tokens=2000),
        agents=[], limitations=[], agent_obs=[_candidate()[0].observations[0]], notes_by_ref={}, partial=False,
        cancelled=False, stage_state="completed", stage_reason=None)
    stage.validate(None, _Job(), _Seam(), ReviewBudget(12, 4000), load_limits(), spec, reg=load_registry(ROOT),
                   snap_root=tmp_path, files={}, index=None, known_obs=[], now=NOW, stop=None,
                   eligible_paths=frozenset({"app.js"}))
    assert written == [NOW, NOW]
