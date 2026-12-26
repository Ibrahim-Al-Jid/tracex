"""Stage ``specialist_analysis``: the Analysis Lead's plan, and each specialist task under its share of the budget.

This is the glue between the deterministic pipeline and the model layer, and it runs outside any database transaction
while a model is being called: every ``agent_runs`` write is its own short, lease-fenced transaction through
:mod:`tracex.engine.state`, and the report is published later from what this stage returns.

The Analysis Lead (code) assigns observations to owning specialists and skips tasks with a reason; each specialist task
runs under its share of the one review budget, and what it proposes passes the evidence gate or is dropped.

Resume (H1, H2). Every specialist task is a unit like D6's: its outcome and usage are committed with an immutable
checkpoint in one fenced transaction, a resumed attempt reloads that outcome instead of dispatching again, and the shares
are re-derived from the reloaded usage, so a crash can neither double the calls nor reset the budget. Every row names its
unit, so ``uq_agent_runs_run_id_unit_id_attempt`` guards it, and a row left open by a dead generation is closed the
moment a newer attempt starts the same unit.

Nothing here makes a model call unless a ``SpecialistSeam`` was supplied.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Coroutine, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Engine

from tracex.seam import (
    DECLARED_REVIEWER_ID,
    R_BUDGET,
    AgentProfile,
    AgentSide,
    AgentTask,
    BudgetShares,
    LeadPlan,
    PolicyBudget,
    ReviewBudget,
    TaskOutcome,
    agent_side,
)
from tracex.core.limits import Limits
from tracex.core.model_contracts import StaticFallback
from tracex.core.snapshot import SnapshotFile
from tracex.core.stop import StopSignal
from tracex.deterministic.catalog import Registry
from tracex.deterministic.plan import ScanPlan
from tracex.engine.state import commit_outcome, load_committed, record_agent_run, record_skip, usage_for
from tracex.infrastructure.jobs import leases
from tracex.modules.code_intelligence.model import CodeIndex
from tracex.modules.reviews.stages import SPECIALIST_ANALYSIS
from tracex.seam import SpecialistSeam as SpecialistSeam

AGENT_RULE_PREFIX = "agent:"

REVIEWER_ID = "AGT-003"

REVIEW_UNIT = "d5:review"

R_NO_SOURCE = "source_not_shown"

R_PARTIAL_SOURCE = "partial_source_shown"

R_PARTIAL_REVIEW = "partial_review"

R_CANCELLED = "cancelled"

R_REVIEWER_UNAVAILABLE = "reviewer_not_available"

#: The public reason a declaration the review's policy allocation had no room for is recorded with. It is the code the
#: status contract already carries for "the model budget for this review ran out before this step finished", so nothing
#: new is published; the count and the cap are said in the report's limitations.
R_POLICY_CAP = "budget_exhausted"

@dataclass
class AgentRecord:
    agent_id: str
    state: str  # completed | skipped | failed | cancelled
    reason: str | None
    coverage: str  # executed | failed | budget_limited | skipped
    model_calls: int = 0
    charged_tokens: int = 0
    eligible: int = 0  # observations (specialists) or candidates (reviewer) the agent was meant to look at
    reviewed: int = 0  # how many of them it was actually shown, or actually reviewed
    omissions: list[tuple[str, str]] = field(default_factory=list)  # (path, reason) the context builder left out
    coverage_reason: str | None = None  # the coverage row's reason; ``reason`` stays the agent row's own
    # D4: the marked static answer when this agent's model was unreachable, so the report can say so. The agent row
    # keeps the public reason code; this is the contract object the report copies into its fallbacks list.
    fallback: StaticFallback | None = None

@dataclass
class SpecialistStage:
    lead: LeadPlan
    shares: BudgetShares | None
    agents: list[AgentRecord]
    limitations: list[str]
    agent_obs: list[dict[str, Any]]
    notes_by_ref: dict[str, list[str]]
    partial: bool
    cancelled: bool
    stage_state: str  # specialist_analysis stage: completed | skipped | failed
    stage_reason: str | None
    specialist_unavailable: bool = False  # every specialist task ended because the model could not be reached

def _agent_obs(outcome: TaskOutcome, agent_id: str) -> list[dict[str, Any]]:
    return [{"kind": "agent_candidate", "rule_id": AGENT_RULE_PREFIX + agent_id, "weakness_id": c.weakness_id,
             "locator": {"path": c.locator.path, "start_line": c.locator.start_line, "end_line": c.locator.end_line},
             "payload": {"claim": c.claim, "rationale": c.rationale, "agent_id": agent_id}, "capability": None, "tool_id": None}
            for c in outcome.candidates]

def _agent_record(agent_id: str, outcome: TaskOutcome) -> AgentRecord:
    """What coverage says about one agent: how many observations it was shown, and why not all (M6)."""
    coverage, reason = outcome.coverage, outcome.reason
    cov_reason = reason
    if outcome.state == "completed" and outcome.eligible:
        if outcome.shown == 0:
            coverage, cov_reason = "failed", R_NO_SOURCE
        elif outcome.shown < outcome.eligible:
            cov_reason = R_PARTIAL_SOURCE
    return AgentRecord(agent_id, outcome.state, reason, coverage, outcome.model_calls, outcome.charged_tokens,
                       outcome.eligible, outcome.shown, list(outcome.omissions), cov_reason, outcome.fallback)

def _declared_record(agent_id: str, outcomes: Sequence[TaskOutcome], attempted: int) -> AgentRecord:
    """One coverage record for the policy review's whole run, the way every other agent has one (P6.3).

    The policy specialist runs one task per declaration, but it is one agent in the run's coverage, so the tasks are
    summarised here rather than each claiming a row. Only a task that finished with an answer counted as assessed: one
    that failed, ran out of budget or was cancelled assessed nothing and is counted in neither number. ``eligible`` is
    what the stage actually attempted, and a declaration the allocation had no room for is not attempted at all - it
    stays out of this record and is named, with its reference, in the report's limitations instead.
    """
    assessed = [o for o in outcomes if o.state == "completed"]
    failed = [o for o in outcomes if o.state == "failed"]
    state = "completed" if assessed else ("cancelled" if any(o.state == "cancelled" for o in outcomes) else "failed")
    reason = None if assessed else next((o.reason for o in outcomes if o.reason is not None), None)
    # Why the record is not whole: a task that failed says so with its own reason, and otherwise a completed task whose
    # context the builder could not fully show is the partial-source case every other agent already reports.
    coverage_reason = failed[0].reason if failed else (R_PARTIAL_SOURCE if assessed and len(assessed) < attempted else None)
    omissions = [m for o in outcomes for m in o.omissions]
    fallback = next((o.fallback for o in outcomes if o.fallback is not None), None)
    # A run whose declarations the budget stopped before any call reads the way a starved specialist task reads,
    # ``budget_limited``; a genuine failure stays a failure, and a mixed run keeps the failure's own reason.
    if assessed:
        coverage = "executed"
    elif failed and all(o.coverage == "budget_limited" for o in failed):
        coverage = "budget_limited"
    else:
        coverage = "failed"
    return AgentRecord(agent_id, state, reason, coverage,
                       sum(o.model_calls for o in outcomes), sum(o.charged_tokens for o in outcomes), attempted,
                       len(assessed), omissions, coverage_reason, fallback)

def per_call(budget: ReviewBudget) -> int:
    """What a call that died in flight is presumed to have charged on restore: one call's share of the review's tokens.

    The same rule the D6 unit rows use. Charging the whole remaining pool would let one dead call refund nothing and
    take everything, so a crashed reviewer could never run again.
    """
    return budget.token_limit // max(1, budget.call_limit)

def clamped_share(budget: ReviewBudget, share_calls: int, share_tokens: int) -> tuple[int, int]:
    """A task's share, clamped to what the one review budget still holds."""
    calls_left = max(0, budget.call_limit - budget.usage.calls)
    tokens_left = budget.remaining_tokens
    if budget.stopped:
        return 0, 0
    return min(share_calls, calls_left), min(share_tokens, tokens_left)

log = logging.getLogger(__name__)

async def _watched_run(profile: Any, task: Any, ctx: Any, user_suffix: str, model: Any, generate: Any,
                       stop: StopSignal | None, side: AgentSide | None = None) -> TaskOutcome:
    """Run one task with an event that is set when the run is stopped.

    ``run_task`` takes an ``asyncio.Event`` and hands it to the gateway, which checks it before every dispatch and
    races the call against it. Each call site used to pass a fresh ``Event()`` that nobody ever set, so a cancel during
    a model call was not seen until the provider answered or the deadline passed, the run stayed running and the tokens
    kept being charged. The watcher used to ask the run's own row once a second, which is a database read per second per
    running call; it now waits on the run's stop signal, which the process that already watches the run fills, and is
    cancelled with the task. A caller that passes no signal gets no watcher: the call runs to its own end and the stop
    is seen at the next boundary.
    """
    side = side or agent_side()
    cancelled = asyncio.Event()

    async def watch(signal: StopSignal) -> None:
        await signal.wait()
        cancelled.set()

    watcher = asyncio.create_task(watch(stop)) if stop is not None else None
    try:
        return await side.run_task(profile, task, ctx, user_suffix, model, generate, cancelled)
    finally:
        if watcher is not None:
            watcher.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await watcher

@contextlib.contextmanager
def one_loop() -> Iterator[asyncio.AbstractEventLoop]:
    """One event loop for a whole stage's model work, closed when the stage is done.

    Every model task used to call ``asyncio.run``, which builds a loop, runs one coroutine and tears the loop down again
    for each task in the review. The tasks are sequential by design, so one loop per stage runs them in the same order
    with the same cancellation and the same exceptions, and pays the setup once (IMP-33). A loop is not shared across
    stages: a stage that ends leaves nothing running behind it.
    """
    loop = asyncio.new_event_loop()
    try:
        yield loop
    finally:
        loop.close()


def run_in(loop: asyncio.AbstractEventLoop, coro: Coroutine[Any, Any, Any]) -> Any:  # the coroutine type is asyncio's own
    """Run one coroutine on the stage's loop and return its result, raising whatever it raised."""
    return loop.run_until_complete(coro)


def run_specialists(engine: Engine, job: leases.ClaimedJob, seam: SpecialistSeam | None, budget: ReviewBudget | None,
                    limits: Limits, *, reg: Registry, plan: ScanPlan, snap_root: Path, files: Mapping[str, SnapshotFile],
                    index: CodeIndex | None, known_obs: Sequence[dict[str, Any]], now: datetime,
                    stop: StopSignal | None, profiles: Mapping[str, AgentProfile] | None = None,
                    side: AgentSide | None = None) -> SpecialistStage:
    """Stage ``specialist_analysis``: plan the tasks, run or reload each one, and collect what survived the gates."""
    side = side or agent_side()
    profs = dict(profiles or side.load_profiles())
    agents: list[AgentRecord] = []
    limitations: list[str] = []
    agent_obs: list[dict[str, Any]] = []
    notes_by_ref: dict[str, list[str]] = {}
    partial = cancelled = False
    stage_state: str = "skipped"
    stage_reason: str | None = "model_not_configured"
    total_calls, total_tokens = seam.totals(limits) if seam is not None else (0, 0)
    policy = PolicyBudget.from_limits(limits)
    lead = side.plan_tasks(str(job.run_id), "source", profs, known_obs, plan, reg.capabilities,
                      total_calls=total_calls, total_tokens=total_tokens, policy=policy)
    if seam is None or budget is None:
        return SpecialistStage(lead, None, agents, limitations, agent_obs, notes_by_ref, False, False, stage_state, stage_reason)
    stage_state, stage_reason = "completed", None
    shares = BudgetShares(total_calls - total_calls // 3, total_tokens - total_tokens // 3, len(lead.tasks),
                          lead.reviewer_calls, lead.reviewer_tokens)
    for skip in lead.skips:
        record_skip(engine, job, skip.agent_id, profs[skip.agent_id].profile_version, skip.reason, now)
        agents.append(AgentRecord(skip.agent_id, "skipped", skip.reason, "skipped"))
        limitations.append(f"{skip.agent_id} skipped: {skip.detail}")
    with one_loop() as loop:
        for task in lead.tasks:
            prof = profs[task.agent_id]
            unit = f"d5:{task.agent_id}"
            loaded = load_committed(engine, job, unit)  # a committed task is reloaded, never dispatched again
            if loaded is not None:
                outcome = loaded[0]
            else:
                if cancelled or (stop is not None and stop.stopped):
                    cancelled = True
                    break
                calls, toks = clamped_share(budget, *shares.next_share())
                task = AgentTask(task.task_id, task.agent_id, task.items, task.allowed_capabilities, calls, toks)
                rid = record_agent_run(engine, job, SPECIALIST_ANALYSIS, task.agent_id, task.task_id,
                                       prof.profile_version,
                                       {"max_calls": calls, "max_tokens": toks, "restore_tokens": per_call(budget)},
                                       "running", now, unit_id=unit)
                ctx = side.build_context(prof, task, root=snap_root, files=files, index=index, weaknesses=reg.weaknesses,
                                    max_file_bytes=limits.model_eligible_file_bytes, share_code=seam.sharing_now())
                if calls <= 0 or toks <= 0:  # the one budget has nothing left for this task: no call is made
                    outcome = TaskOutcome("failed", R_BUDGET, "budget_limited", eligible=len(task.items), shown=len(ctx.included_refs))
                else:
                    outcome = run_in(loop, _watched_run(prof, task, ctx, "", seam.model, seam.generate_for(rid, budget),
                                                       stop, side))
                if outcome.state == "cancelled":
                    record_agent_run(engine, job, "", "", "", "", {}, "cancelled", now, rid, None, usage_for(outcome, budget), ended=True)
                    cancelled = True
                    break
                commit_outcome(engine, job, unit, outcome, budget, now, rid)
            shares.record(outcome.model_calls, outcome.charged_tokens)
            agents.append(_agent_record(task.agent_id, outcome))
            if outcome.state == "failed":
                partial = True
                limitations.append(f"{task.agent_id} did not finish ({outcome.reason}); deterministic findings are unchanged")
                if outcome.coverage == "budget_limited":
                    stage_reason = None
            elif outcome.eligible and outcome.shown < outcome.eligible:
                partial = True
                limitations.append(f"{task.agent_id} was shown the source for {outcome.shown} of {outcome.eligible} observations")
            agent_obs += _agent_obs(outcome, task.agent_id)
            for it in outcome.interpretations:
                notes_by_ref.setdefault(it.evidence_ref, []).append(it.text)
            for code in outcome.rejected:
                limitations.append(f"{task.agent_id}: an item was dropped by the evidence check ({code})")
        # The declarations (P6.3): one task each, on the policy specialist's own allocation, which is cut from nobody
        # else's share and does not inherit their carry-over. The unit id carries the declaration's ordinal because a
        # unit is what a resumed attempt reloads, and one unit per agent would make the second declaration read the
        # first one's outcome.
        declared_outcomes: list[TaskOutcome] = []
        declared_attempted = 0
        for declared_task in lead.declared_tasks:
            if cancelled or (stop is not None and stop.stopped):
                cancelled = True
                break
            declared_prof = profs[declared_task.agent_id]
            unit = f"d5:{declared_task.agent_id}:{declared_task.task_id.rsplit(':', 1)[-1]}"
            loaded = load_committed(engine, job, unit)
            if loaded is not None:
                declared_outcome = loaded[0]
            else:
                calls, toks = clamped_share(budget, declared_task.max_calls, declared_task.max_tokens)
                rid = record_agent_run(engine, job, SPECIALIST_ANALYSIS, declared_task.agent_id,
                                       declared_task.task_id, declared_prof.profile_version,
                                       {"max_calls": calls, "max_tokens": toks, "restore_tokens": per_call(budget)},
                                       "running", now, unit_id=unit)
                ctx = side.build_context(declared_prof, declared_task, root=snap_root, files=files, index=index,
                                    weaknesses=reg.weaknesses, max_file_bytes=limits.model_eligible_file_bytes,
                                    share_code=seam.sharing_now())
                if calls <= 0 or toks <= 0:  # the review's budget is spent: this declaration is not assessed
                    declared_outcome = TaskOutcome("failed", R_BUDGET, "budget_limited",
                                                   eligible=len(declared_task.items), shown=len(ctx.included_refs))
                else:
                    declared_outcome = run_in(loop, _watched_run(declared_prof, declared_task, ctx, "", seam.model,
                                                                 seam.generate_for(rid, budget), stop, side))
                if declared_outcome.state == "cancelled":
                    record_agent_run(engine, job, "", "", "", "", {}, "cancelled", now, rid, None,
                                     usage_for(declared_outcome, budget), ended=True)
                    cancelled = True
                    break
                commit_outcome(engine, job, unit, declared_outcome, budget, now, rid)
            declared_attempted += 1
            declared_outcomes.append(declared_outcome)
            if declared_outcome.state == "failed":
                partial = True
                limitations.append(f"{declared_task.agent_id} did not finish ({declared_outcome.reason}); the declared "
                                   "statement it was given is not assessed")
        if declared_outcomes:
            agents.append(_declared_record(DECLARED_REVIEWER_ID, declared_outcomes, declared_attempted))
    if lead.not_assessed:
        # One internal skip row, exactly as a skipped agent is recorded everywhere else: record_skip keys its row on
        # d5:skip:<agent>, so a run has one of them and this stays one call however many declarations the cap left over.
        record_skip(engine, job, DECLARED_REVIEWER_ID, profs[DECLARED_REVIEWER_ID].profile_version, R_POLICY_CAP, now)
        # The report's own sentence names the count, the cap and each statement by its stable reference, so a reader can
        # see what was not relied on. The references live here and nowhere else: not in a coverage row, not as a finding
        # and not as a claim that anything was assessed.
        named = ", ".join(lead.not_assessed)
        limitations.append(f"{len(lead.not_assessed)} declared statement(s) were not assessed: the policy review budget "
                           f"cap ({policy.calls_per_review} calls / {policy.tokens_per_review} tokens) was reached, so "
                           f"these were not relied on: {named}")
    ran = [a for a in agents if a.state != "skipped"]
    unavailable = bool(lead.tasks) and bool(ran) and all(a.state == "failed" and a.reason == "model_unavailable" for a in ran)
    if lead.tasks and agents and all(a.state == "failed" for a in ran) and any(a.state == "failed" for a in agents):
        stage_state, stage_reason = "failed", next(a.reason for a in agents if a.state == "failed")
    return SpecialistStage(lead, shares, agents, limitations, agent_obs, notes_by_ref, partial, cancelled, stage_state,
                           stage_reason, unavailable)
