"""Specialist analysis and validation for one review (D5, R1.5; Blueprint 04 and 05).

This is the glue between the deterministic pipeline and the model layer. It runs outside any database transaction while a
model is being called: every ``agent_runs`` write is its own short, lease-fenced transaction, and the report is published
later by ``pipeline._publish`` from what this module returns.

Two stages, in this order, each with its own stage row in ``pipeline.process_job``:

``run_specialists`` (stage ``specialist_analysis``)
1. the Analysis Lead (code) assigns observations to owning specialists and skips tasks with a reason;
2. each specialist task runs under its share of the one review budget; what it proposes passes the evidence gate or is
   dropped.

``validate`` (stage ``validation``)
3. deterministic observations are clustered first and never touched again; proposed candidates become separate clusters;
4. the validation policy decides every cluster; the conditional reviewer sees only the clusters the policy left unresolved.

Resume (H1, H2). Every specialist task and every reviewer call is a unit like D6's: its outcome and usage are committed
with an immutable checkpoint in one fenced transaction, a resumed attempt reloads that outcome instead of dispatching
again, and the shares are re-derived from the reloaded usage, so a crash can neither double the calls nor reset the
budget. The budget itself is the single ``ReviewBudget`` that ``process_job`` builds and restores from durable usage.
Every row names its unit, so ``uq_agent_runs_run_id_unit_id_attempt`` guards it, and a row left open by a dead
generation is closed the moment a newer attempt starts the same unit.

Nothing here makes a model call unless a ``SpecialistSeam`` was supplied. The worker supplies one now, built per run from the
connection the scan pinned (ADR-037), so a scan whose account had a ready connection dispatches specialists; a scan that
pinned no connection is skipped with the public reason ``model_not_configured``, and validation still runs, deterministically.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, text

from tracex.core.limits import Limits
from tracex.infrastructure.jobs import leases
from tracex.intelligence.agents.context import build_context
from tracex.intelligence.agents.contracts import AgentCandidate, Interpretation, ReviewerOutput, SpecialistOutput
from tracex.intelligence.agents.profiles import AgentProfile, load_profiles
from tracex.intelligence.agents.runtime import R_BUDGET, GenerateFn, RunModel, TaskOutcome, run_task
from tracex.intelligence.agents.tasks import AgentTask
from tracex.intelligence.models.budget import ReviewBudget
from tracex.intelligence.models.contracts import StaticFallback
from tracex.intelligence.orchestration.lead import BudgetShares, LeadPlan, evidence_item, plan_tasks
from tracex.intelligence.orchestration.units import _check_run_open
from tracex.intelligence.tools.applicability import ScanPlan
from tracex.intelligence.tools.registry import Registry
from tracex.modules.code_intelligence.model import CodeIndex
from tracex.modules.findings.identity import Cluster, cluster_candidates_apart
from tracex.modules.ingestion.snapshot import SnapshotFile
from tracex.modules.reviews import recovery
from tracex.modules.validation import policy

AGENT_RULE_PREFIX = "agent:"
REVIEWER_ID = "AGT-003"
REVIEW_UNIT = "d5:review"

#: Public reason codes of the coverage rows this module writes (fixed words in ``status.REASON_MESSAGES``).
R_NO_SOURCE = "source_not_shown"
R_PARTIAL_SOURCE = "partial_source_shown"
R_PARTIAL_REVIEW = "partial_review"
R_CANCELLED = "cancelled"
R_REVIEWER_UNAVAILABLE = "reviewer_not_available"


class SeamRefused(Exception):  # noqa: N818 - a refusal, named for what it is
    """The caller asked for more model budget than the review's limits allow."""


@dataclass(frozen=True)
class SpecialistSeam:
    """What a caller supplies to turn model analysis on: how to call a pinned model.

    The review's budget is not the caller's to set: ``process_job`` builds one ``ReviewBudget`` from
    ``limits.model_calls_per_review`` and ``limits.total_tokens_per_review`` and hands it to ``generate_for``, which
    must dispatch every call through it. ``request_calls`` and ``request_tokens`` can only ask for less: a value
    above the limit is refused with ``SeamRefused`` before any work starts, a lower one lowers the shares.

    ``generate_for`` receives the id of the ``agent_runs`` row a call belongs to, so usage can be recorded under it,
    and the review's budget. The seam never carries a key: the gateway behind ``generate_for`` resolves credentials.
    ``share_code`` is the account's code-sharing choice (``accounts.share_code_with_models``) as it stood when the seam
    was built; it is only the starting value, and callers ask ``sharing_now()`` so a setting turned off mid-run is
    honoured. ``False`` sends no source.
    """

    generate_for: Callable[[uuid.UUID, ReviewBudget], GenerateFn]
    model: RunModel
    share_code: bool = False
    share_code_source: Callable[[], bool] | None = None
    request_calls: int | None = None
    request_tokens: int | None = None

    def sharing_now(self) -> bool:
        """Whether source may be sent right now: the live source when the seam has one, else the fixed ``share_code``.

        A privacy setting has to mean off the moment it is turned off, so the task loop asks this before it builds each
        task's context and never keeps an answer from earlier in the run. A source that cannot answer counts as off:
        a failure to read the choice never sends source.
        """
        if self.share_code_source is None:
            return self.share_code
        try:
            return bool(self.share_code_source())
        except Exception:  # noqa: BLE001 - the safe answer to "may I send source?" is no, whatever went wrong
            return False

    def totals(self, limits: Limits) -> tuple[int, int]:
        """The call and token totals the shares are cut from: the limits, or less when the caller asked for less."""
        calls, tokens = limits.model_calls_per_review, limits.total_tokens_per_review
        if (self.request_calls is not None and self.request_calls > calls) or (
                self.request_tokens is not None and self.request_tokens > tokens):
            raise SeamRefused("the specialist seam asked for more model budget than the review limits allow")
        return (min(calls, self.request_calls) if self.request_calls is not None else calls,
                min(tokens, self.request_tokens) if self.request_tokens is not None else tokens)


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


@dataclass
class Analysis:
    clusters: list[Cluster]
    decisions: dict[str, policy.Decision]  # by cluster fingerprint, the final decision
    first_decisions: dict[str, policy.Decision]  # deterministic decision, kept when a reviewer changed or annotated it
    agents: list[AgentRecord]
    notes: dict[str, list[str]]  # fingerprint -> interpretation texts (AGT-002) shown next to the finding
    stage_state: str  # specialist_analysis stage: completed | skipped | failed
    stage_reason: str | None
    limitations: list[str]
    partial: bool
    cancelled: bool = False


def _line_counts(root: Path, paths: set[str]) -> dict[str, int]:
    """Lines per file, counted by ``\\n`` the way the context builder and the tools count them, without loading the file."""
    out: dict[str, int] = {}
    for rel in paths:
        try:
            with (root / rel).open("rb") as handle:
                total, last = 0, b""
                while chunk := handle.read(1 << 20):
                    total += chunk.count(b"\n")
                    last = chunk[-1:]
                out[rel] = total + (1 if last and last != b"\n" else 0)
        except OSError:
            continue
    return out


def _agent_obs(outcome: TaskOutcome, agent_id: str) -> list[dict[str, Any]]:
    return [{"kind": "agent_candidate", "rule_id": AGENT_RULE_PREFIX + agent_id, "weakness_id": c.weakness_id,
             "locator": {"path": c.locator.path, "start_line": c.locator.start_line, "end_line": c.locator.end_line},
             "payload": {"claim": c.claim, "rationale": c.rationale, "agent_id": agent_id}, "capability": None, "tool_id": None}
            for c in outcome.candidates]


# ---------- durable rows: one row per (run, unit, attempt), outcomes with an immutable checkpoint ----------


def _record_run(engine: Engine, job: leases.ClaimedJob, stage_id: str, agent: str, task_key: str, version: str,
                budget: Mapping[str, int], state: str, now: datetime, run_id: uuid.UUID | None = None,
                reason: str | None = None, usage: Mapping[str, Any] | None = None, ended: bool = False,
                unit_id: str | None = None) -> uuid.UUID:
    """Insert or update one agent_runs row in its own fenced transaction. Never held open across a model call.

    An insert names its unit (``unit_id``, default one derived from the agent and task key) and takes the next attempt
    number of that unit; any row of the unit still open belongs to a dead generation and is closed first. The unique
    index on (run, unit, attempt) then refuses a duplicate that slips past.
    """
    with engine.begin() as c:
        leases.require_current(c, job)
        if run_id is None:
            unit = unit_id or f"d5:{agent}:{task_key}"
            stage = c.execute(text("SELECT id FROM stage_runs WHERE project_id=:p AND run_id=:r AND stage_id=:s"),
                              {"p": job.project_id, "r": job.run_id, "s": stage_id}).scalar_one()
            c.execute(text("UPDATE agent_runs SET state='failed', reason='internal_error', ended_at=:n, updated_at=:n "
                           "WHERE project_id=:p AND run_id=:r AND unit_id=:u AND state IN ('queued','running')"),
                      {"n": now, "p": job.project_id, "r": job.run_id, "u": unit})
            attempt = c.execute(text("SELECT COALESCE(max(attempt),0)+1 FROM agent_runs WHERE project_id=:p AND run_id=:r "
                                     "AND unit_id=:u"), {"p": job.project_id, "r": job.run_id, "u": unit}).scalar_one()
            new_id: uuid.UUID = c.execute(
                text("INSERT INTO agent_runs(project_id,run_id,stage_run_id,profile_version,budget,state,usage,agent_id,task_key,"
                     "reason,started_at,ended_at,unit_id,attempt) VALUES (:p,:r,:s,:v,CAST(:b AS jsonb),:st,CAST(:u AS jsonb),:a,"
                     ":k,:re,:n,CASE WHEN :e THEN CAST(:n AS timestamptz) END,:un,:at) RETURNING id"),
                {"p": job.project_id, "r": job.run_id, "s": stage, "v": version, "b": json.dumps(dict(budget)), "st": state,
                 "u": json.dumps(dict(usage or {})), "a": agent, "k": task_key, "re": reason, "n": now, "e": ended,
                 "un": unit, "at": attempt}).scalar_one()
            return new_id
        c.execute(text("UPDATE agent_runs SET state=:st, reason=:re, usage=CAST(:u AS jsonb), "
                       "ended_at=CASE WHEN :e THEN CAST(:n AS timestamptz) ELSE ended_at END, updated_at=:n "
                       "WHERE id=:i AND project_id=:p"),
                  {"st": state, "re": reason, "u": json.dumps(dict(usage or {})), "n": now, "e": ended, "i": run_id,
                   "p": job.project_id})
    return run_id


def _record_skip(engine: Engine, job: leases.ClaimedJob, agent: str, version: str, reason: str, now: datetime) -> None:
    """The row of a skipped specialist. One per run: a resumed attempt finds it there and adds nothing."""
    with engine.begin() as c:
        leases.require_current(c, job)
        stage = c.execute(text("SELECT id FROM stage_runs WHERE project_id=:p AND run_id=:r AND stage_id='specialist_analysis'"),
                          {"p": job.project_id, "r": job.run_id}).scalar_one()
        c.execute(text("INSERT INTO agent_runs(project_id,run_id,stage_run_id,profile_version,budget,state,usage,agent_id,task_key,"
                       "reason,started_at,ended_at,unit_id,attempt) VALUES (:p,:r,:s,:v,'{}'::jsonb,'skipped','{}'::jsonb,:a,:k,"
                       ":re,:n,:n,:un,1) ON CONFLICT (run_id,unit_id,attempt) WHERE unit_id IS NOT NULL DO NOTHING"),
                  {"p": job.project_id, "r": job.run_id, "s": stage, "v": version, "a": agent, "k": f"{job.run_id}:{agent}",
                   "re": reason, "n": now, "un": f"d5:skip:{agent}"})


def _outcome_payload(o: TaskOutcome) -> dict[str, Any]:
    return {
        "state": o.state, "reason": o.reason, "coverage": o.coverage,
        "specialist": o.specialist.model_dump(mode="json") if o.specialist else None,
        "reviewer": o.reviewer.model_dump(mode="json") if o.reviewer else None,
        "candidates": [c.model_dump(mode="json") for c in o.candidates],
        "interpretations": [i.model_dump(mode="json") for i in o.interpretations],
        "rejected": list(o.rejected), "model_calls": o.model_calls, "charged_tokens": o.charged_tokens,
        "fallback": o.fallback.model_dump(mode="json") if o.fallback else None,
        "reviewed_refs": list(o.reviewed_refs), "attempts": o.attempts, "eligible": o.eligible, "shown": o.shown,
        "omissions": [list(x) for x in o.omissions],
    }


def _outcome_from_payload(d: Mapping[str, Any]) -> TaskOutcome:
    return TaskOutcome(
        d["state"], d["reason"], d["coverage"],
        specialist=SpecialistOutput.model_validate(d["specialist"]) if d.get("specialist") else None,
        reviewer=ReviewerOutput.model_validate(d["reviewer"]) if d.get("reviewer") else None,
        candidates=tuple(AgentCandidate.model_validate(c) for c in d.get("candidates", [])),
        interpretations=tuple(Interpretation.model_validate(i) for i in d.get("interpretations", [])),
        rejected=tuple(d.get("rejected", [])), model_calls=int(d["model_calls"]), charged_tokens=int(d["charged_tokens"]),
        fallback=StaticFallback.model_validate(d["fallback"]) if d.get("fallback") else None,
        reviewed_refs=tuple(d.get("reviewed_refs", [])), attempts=int(d.get("attempts", 0)), eligible=int(d.get("eligible", 0)),
        shown=int(d.get("shown", 0)), omissions=tuple((str(a), str(b)) for a, b in d.get("omissions", [])))


def _usage(o: TaskOutcome, budget: ReviewBudget) -> dict[str, Any]:
    # ``budget_stopped`` is the hard-stop flag: a restarted attempt restores it, so a review that stopped stays stopped.
    return {"model_calls": o.model_calls, "charged_tokens": o.charged_tokens, "budget_stopped": budget.stopped}


def _load_committed(engine: Engine, job: leases.ClaimedJob, unit: str) -> tuple[TaskOutcome, uuid.UUID | None] | None:
    """The outcome a committed checkpoint recorded for a unit, verified against its digest, or None."""
    with engine.begin() as c:
        leases.require_current(c, job)
        cp = recovery.committed(c, job, unit)
        if cp is None:
            return None
        payload = cp.payload or {}
        ref = payload.get("row")
        if ref is not None:
            row = c.execute(text("SELECT id, state, reason, usage FROM agent_runs WHERE project_id=:p AND id=:i"),
                            {"p": job.project_id, "i": ref}).one()
            recovery.verify(cp, [[str(row.id), row.state, row.reason, dict(row.usage or {})]])
            return _outcome_from_payload(payload["outcome"]), row.id
        recovery.verify(cp, [[unit, payload["outcome"]["state"], payload["outcome"]["reason"],
                              payload["outcome"]["model_calls"], payload["outcome"]["charged_tokens"]]])
        return _outcome_from_payload(payload["outcome"]), None


def _commit_outcome(engine: Engine, job: leases.ClaimedJob, unit: str, outcome: TaskOutcome, budget: ReviewBudget,
                    now: datetime, row_id: uuid.UUID | None) -> None:
    """Finish a unit: its row state and usage, and an immutable checkpoint, in one fenced transaction (H1).

    A cancel that landed during the call wins over the outcome, so nothing is committed for a cancelled run.
    """
    usage = _usage(outcome, budget)
    with engine.begin() as c:
        leases.require_current(c, job)
        _check_run_open(c, job)
        if row_id is not None:
            c.execute(text("UPDATE agent_runs SET state=:st, reason=:re, usage=CAST(:u AS jsonb), ended_at=:n, updated_at=:n "
                           "WHERE id=:i AND project_id=:p"),
                      {"st": outcome.state, "re": outcome.reason, "u": json.dumps(usage), "n": now, "i": row_id,
                       "p": job.project_id})
            ref: list[list[Any]] = [[str(row_id), outcome.state, outcome.reason, usage]]
        else:
            ref = [[unit, outcome.state, outcome.reason, outcome.model_calls, outcome.charged_tokens]]
        recovery.write(c, job, unit, recovery.digest_of(ref),
                       {"outcome": _outcome_payload(outcome), "row": str(row_id) if row_id else None})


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


def _per_call(budget: ReviewBudget) -> int:
    """What a call that died in flight is presumed to have charged on restore: one call's share of the review's tokens.

    The same rule the D6 unit rows use. Charging the whole remaining pool would let one dead call refund nothing and
    take everything, so a crashed reviewer could never run again.
    """
    return budget.token_limit // max(1, budget.call_limit)


def _clamped_share(budget: ReviewBudget, share_calls: int, share_tokens: int) -> tuple[int, int]:
    """A task's share, clamped to what the one review budget still holds."""
    calls_left = max(0, budget.call_limit - budget.usage.calls)
    tokens_left = budget.remaining_tokens
    if budget.stopped:
        return 0, 0
    return min(share_calls, calls_left), min(share_tokens, tokens_left)


log = logging.getLogger(__name__)

#: How often the watcher asks the run whether it was stopped while a model call is in flight. A human cancel does not
#: need better than this, and one read a second is nothing beside a model call that runs for tens of seconds.
STOP_POLL_SECONDS = 1.0


async def _stop_asked(should_stop: Callable[[], bool]) -> bool:
    """Whether a stop was asked for. A check that fails is not a stop.

    The pipeline's check is a database read on a pooled connection, so a transient error there used to kill the watcher
    task, and the ``finally`` that awaits it then re-raised into a model answer that had already come back. A check that
    cannot answer keeps the call running and says so in the log, the same way the tool path treats it
    (``dispatcher._stop_asked``). The read runs on a thread so a slow one cannot hold the event loop a model call needs.
    """
    try:
        return await asyncio.to_thread(should_stop)
    except Exception:  # noqa: BLE001 - a check that cannot answer is not a stop
        log.warning("the stop check failed during a model call; treating it as not stopped", exc_info=True)
        return False


async def _watched_run(profile: Any, task: Any, ctx: Any, user_suffix: str, model: Any, generate: Any,
                       should_stop: Callable[[], bool]) -> TaskOutcome:
    """Run one task with an event that is set when the run is stopped.

    ``run_task`` takes an ``asyncio.Event`` and hands it to the gateway, which checks it before every dispatch and
    races the call against it. Each call site used to pass a fresh ``Event()`` that nobody ever set, so a cancel during
    a model call was not seen until the provider answered or the deadline passed, the run stayed running and the tokens
    kept being charged. The watcher polls the run's own stop flag while the task runs and is cancelled with it.
    """
    cancelled = asyncio.Event()

    async def watch() -> None:
        while not cancelled.is_set():
            if await _stop_asked(should_stop):
                cancelled.set()
                return
            await asyncio.sleep(STOP_POLL_SECONDS)  # awaited, so a slow check never stacks up behind itself

    watcher = asyncio.create_task(watch())
    try:
        return await run_task(profile, task, ctx, user_suffix, model, generate, cancelled)
    finally:
        watcher.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await watcher


def run_specialists(engine: Engine, job: leases.ClaimedJob, seam: SpecialistSeam | None, budget: ReviewBudget | None,
                    limits: Limits, *, reg: Registry, plan: ScanPlan, snap_root: Path, files: Mapping[str, SnapshotFile],
                    index: CodeIndex | None, known_obs: Sequence[dict[str, Any]], now: datetime,
                    should_stop: Callable[[], bool], profiles: Mapping[str, AgentProfile] | None = None) -> SpecialistStage:
    """Stage ``specialist_analysis``: plan the tasks, run or reload each one, and collect what survived the gates."""
    profs = dict(profiles or load_profiles())
    agents: list[AgentRecord] = []
    limitations: list[str] = []
    agent_obs: list[dict[str, Any]] = []
    notes_by_ref: dict[str, list[str]] = {}
    partial = cancelled = False
    stage_state: str = "skipped"
    stage_reason: str | None = "model_not_configured"
    total_calls, total_tokens = seam.totals(limits) if seam is not None else (0, 0)
    lead = plan_tasks(str(job.run_id), "source", profs, known_obs, plan, reg.capabilities,
                      total_calls=total_calls, total_tokens=total_tokens)
    if seam is None or budget is None:
        return SpecialistStage(lead, None, agents, limitations, agent_obs, notes_by_ref, False, False, stage_state, stage_reason)
    stage_state, stage_reason = "completed", None
    shares = BudgetShares(total_calls - total_calls // 3, total_tokens - total_tokens // 3, len(lead.tasks),
                          lead.reviewer_calls, lead.reviewer_tokens)
    for skip in lead.skips:
        _record_skip(engine, job, skip.agent_id, profs[skip.agent_id].profile_version, skip.reason, now)
        agents.append(AgentRecord(skip.agent_id, "skipped", skip.reason, "skipped"))
        limitations.append(f"{skip.agent_id} skipped: {skip.detail}")
    for task in lead.tasks:
        prof = profs[task.agent_id]
        unit = f"d5:{task.agent_id}"
        loaded = _load_committed(engine, job, unit)  # a committed task is reloaded, never dispatched again
        if loaded is not None:
            outcome = loaded[0]
        else:
            if cancelled or should_stop():
                cancelled = True
                break
            calls, toks = _clamped_share(budget, *shares.next_share())
            task = AgentTask(task.task_id, task.agent_id, task.items, task.allowed_capabilities, calls, toks)
            rid = _record_run(engine, job, "specialist_analysis", task.agent_id, task.task_id, prof.profile_version,
                              {"max_calls": calls, "max_tokens": toks, "restore_tokens": _per_call(budget)}, "running", now, unit_id=unit)
            ctx = build_context(prof, task, root=snap_root, files=files, index=index, weaknesses=reg.weaknesses,
                                max_file_bytes=limits.model_eligible_file_bytes, share_code=seam.sharing_now())
            if calls <= 0 or toks <= 0:  # the one budget has nothing left for this task: no call is made
                outcome = TaskOutcome("failed", R_BUDGET, "budget_limited", eligible=len(task.items), shown=len(ctx.included_refs))
            else:
                outcome = asyncio.run(_watched_run(prof, task, ctx, "", seam.model, seam.generate_for(rid, budget),
                                                   should_stop))
            if outcome.state == "cancelled":
                _record_run(engine, job, "", "", "", "", {}, "cancelled", now, rid, None, _usage(outcome, budget), ended=True)
                cancelled = True
                break
            _commit_outcome(engine, job, unit, outcome, budget, now, rid)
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
    ran = [a for a in agents if a.state != "skipped"]
    unavailable = bool(lead.tasks) and bool(ran) and all(a.state == "failed" and a.reason == "model_unavailable" for a in ran)
    if lead.tasks and agents and all(a.state == "failed" for a in ran) and any(a.state == "failed" for a in agents):
        stage_state, stage_reason = "failed", next(a.reason for a in agents if a.state == "failed")
    return SpecialistStage(lead, shares, agents, limitations, agent_obs, notes_by_ref, partial, cancelled, stage_state,
                           stage_reason, unavailable)


def validate(engine: Engine, job: leases.ClaimedJob, seam: SpecialistSeam | None, budget: ReviewBudget | None,
             limits: Limits, spec: SpecialistStage, *, reg: Registry, snap_root: Path, files: Mapping[str, SnapshotFile],
             index: CodeIndex | None, known_obs: Sequence[dict[str, Any]], now: datetime, should_stop: Callable[[], bool],
             eligible_paths: frozenset[str], profiles: Mapping[str, AgentProfile] | None = None) -> Analysis:
    """Stage ``validation``: cluster, decide with the policy, and let the conditional reviewer see what is unresolved."""
    profs = dict(profiles or load_profiles())
    agents = list(spec.agents)
    limitations = list(spec.limitations)
    partial = spec.partial
    # Tool observations are clustered first and fixed; a model candidate becomes a separate cluster (H4).
    clusters = cluster_candidates_apart(list(known_obs), list(spec.agent_obs), index)
    counts = _line_counts(snap_root, {str(o["locator"]["path"]) for cl in clusters for o in cl.observations})
    ref_by_obs = {id(o): evidence_item(o).ref for cl in clusters for o in cl.observations}
    subjects = {cl.fingerprint: policy.Subject(
        cl.weakness_id, tuple(cl.observations), counts, eligible_paths,
        frozenset((reg.weaknesses.get(cl.weakness_id) or {}).get("rule_refs", []))) for cl in clusters}
    first = {fp: policy.evaluate(s) for fp, s in subjects.items()}
    final = dict(first)
    cancelled = False
    if seam is not None and budget is not None and spec.shares is not None:
        final, rev_agents, rev_limits, rev_partial, cancelled = _review(
            engine, job, seam, budget, profs, reg, snap_root, files, index, limits, now, should_stop, clusters, subjects,
            first, spec.shares, spec.specialist_unavailable)
        agents += rev_agents
        limitations += rev_limits
        partial = partial or rev_partial
    notes = {cl.fingerprint: sorted({t for o in cl.observations for t in spec.notes_by_ref.get(ref_by_obs[id(o)], [])})
             for cl in clusters}
    return Analysis(clusters, final, first, agents, {k: v for k, v in notes.items() if v}, spec.stage_state,
                    spec.stage_reason, limitations, partial, cancelled)


def analyse(engine: Engine, job: leases.ClaimedJob, seam: SpecialistSeam | None, budget: ReviewBudget | None, limits: Limits,
            *, reg: Registry, plan: ScanPlan, snap_root: Path, files: Mapping[str, SnapshotFile], index: CodeIndex | None,
            known_obs: Sequence[dict[str, Any]], now: datetime, should_stop: Callable[[], bool],
            eligible_paths: frozenset[str], profiles: Mapping[str, AgentProfile] | None = None) -> Analysis:
    """Both stages in one call, for callers that do not need a stage row between them."""
    spec = run_specialists(engine, job, seam, budget, limits, reg=reg, plan=plan, snap_root=snap_root, files=files,
                           index=index, known_obs=known_obs, now=now, should_stop=should_stop, profiles=profiles)
    if spec.cancelled:
        return Analysis([], {}, {}, spec.agents, {}, "completed", None, spec.limitations, spec.partial, cancelled=True)
    return validate(engine, job, seam, budget, limits, spec, reg=reg, snap_root=snap_root, files=files, index=index,
                    known_obs=known_obs, now=now, should_stop=should_stop, eligible_paths=eligible_paths, profiles=profiles)


def _reviewer_coverage(eligible: int, reviewed: int, reasons: list[str]) -> tuple[str, str | None]:
    """The reviewer's coverage state and reason from what it actually reviewed (M5)."""
    if reviewed == eligible:
        return "executed", None
    first = reasons[0] if reasons else R_PARTIAL_REVIEW
    if reviewed == 0:
        return ("budget_limited" if first == R_BUDGET else "failed"), first
    return ("budget_limited" if R_BUDGET in reasons else "executed"), (R_BUDGET if R_BUDGET in reasons else R_PARTIAL_REVIEW)


def _review(engine: Engine, job: leases.ClaimedJob, seam: SpecialistSeam, budget: ReviewBudget,
            profs: Mapping[str, AgentProfile], reg: Registry, root: Path, files: Mapping[str, SnapshotFile],
            index: CodeIndex | None, limits: Limits, now: datetime, should_stop: Callable[[], bool], clusters: list[Cluster],
            subjects: Mapping[str, policy.Subject], first: Mapping[str, policy.Decision], shares: BudgetShares,
            specialists_unavailable: bool,
            ) -> tuple[dict[str, policy.Decision], list[AgentRecord], list[str], bool, bool]:
    """The conditional reviewer: only unresolved candidates, AI-origin first, inside what the specialists left unspent.

    Each reviewed candidate is a checkpointed unit (``d5:review:<fingerprint>``), so a resumed attempt reloads the
    reviews already committed and calls the model only for the rest. The reviewer's pool is the reserved third plus
    what the specialists left; whatever they overshot their own pool by is taken from it (H3).
    """
    prof = profs[REVIEWER_ID]
    pool_calls, pool_tokens = shares.reviewer_pool()
    final: dict[str, policy.Decision] = dict(first)
    todo = sorted((cl for cl in clusters if policy.needs_reviewer(first[cl.fingerprint])),
                  key=lambda cl: (subjects[cl.fingerprint].origin != "agent", cl.weakness_id, cl.path, cl.start_line, cl.fingerprint))
    if not todo:
        return final, [AgentRecord(REVIEWER_ID, "skipped", "no_unresolved_candidates", "skipped")], [], False, False
    if specialists_unavailable:  # the model could not be reached for any specialist: the reviewer has no model either
        _record_skip(engine, job, REVIEWER_ID, prof.profile_version, R_REVIEWER_UNAVAILABLE, now)
        return (final, [AgentRecord(REVIEWER_ID, "skipped", R_REVIEWER_UNAVAILABLE, "skipped", eligible=len(todo))],
                [f"{REVIEWER_ID} did not run: the model could not be reached, so {len(todo)} candidate(s) keep their "
                 "deterministic decisions"], True, False)
    rid = _record_run(engine, job, "validation", REVIEWER_ID, f"{job.run_id}:{REVIEWER_ID}", prof.profile_version,
                      {"max_calls": pool_calls, "max_tokens": pool_tokens, "restore_tokens": _per_call(budget)}, "running", now,
                      unit_id=REVIEW_UNIT)
    used_calls = used_tokens = fresh_calls = fresh_tokens = 0
    reasons: list[str] = []
    reviewed = 0
    cancelled = False
    for cl in todo:
        unit = f"{REVIEW_UNIT}:{cl.fingerprint}"
        loaded = _load_committed(engine, job, unit)
        if loaded is not None:
            outcome = loaded[0]
        else:
            if cancelled or should_stop():
                cancelled = True
                reasons.append(R_CANCELLED)
                continue  # counted as not reviewed
            left_calls, left_tokens = _clamped_share(budget, pool_calls - used_calls, pool_tokens - used_tokens)
            if left_calls <= 0 or left_tokens <= 0:
                reasons.append(R_BUDGET)
                continue
            items = tuple(evidence_item(o) for o in cl.observations)
            task = AgentTask(f"{job.run_id}:{REVIEWER_ID}:{cl.fingerprint}", REVIEWER_ID, items, (), left_calls, left_tokens)
            ctx = build_context(prof, task, root=root, files=files, index=index, weaknesses=reg.weaknesses,
                                max_file_bytes=limits.model_eligible_file_bytes, share_code=seam.sharing_now())
            summary = "POLICY RESULT (computed by the application): " + "; ".join(
                f"{p.name}={p.state}" for p in first[cl.fingerprint].predicates)
            outcome = asyncio.run(_watched_run(prof, task, ctx, summary, seam.model, seam.generate_for(rid, budget),
                                               should_stop))
            if outcome.state == "cancelled":
                cancelled = True
                reasons.append(R_CANCELLED)
                used_calls += outcome.model_calls
                used_tokens += outcome.charged_tokens
                fresh_calls += outcome.model_calls
                fresh_tokens += outcome.charged_tokens
                continue
            _commit_outcome(engine, job, unit, outcome, budget, now, None)
            fresh_calls += outcome.model_calls
            fresh_tokens += outcome.charged_tokens
        used_calls += outcome.model_calls
        used_tokens += outcome.charged_tokens
        if outcome.state != "completed" or outcome.reviewer is None:
            reasons.append(outcome.reason or "internal_error")
            continue
        reviewed += 1
        final[cl.fingerprint] = policy.apply_review(first[cl.fingerprint], subjects[cl.fingerprint], outcome.reviewer)
    unreviewed = len(todo) - reviewed
    cov_state, cov_reason = _reviewer_coverage(len(todo), reviewed, reasons)
    if cancelled:
        # Decided in ADR-032: a stop request means the reviewer did not finish its work, whatever it had reviewed by
        # then, so its coverage is never "executed". (A cancelled run publishes no report, so this record is not shown
        # to a reader; it is kept truthful for the code and the tests that read the analysis.)
        cov_state, cov_reason = "failed", R_CANCELLED
    if cancelled:
        state, reason = "cancelled", None
    elif reviewed == 0:
        state, reason = "failed", reasons[0] if reasons else "internal_error"
    else:
        # The reviewer finished, so its row is completed; a partial or budget-limited review carries the same reason as its
        # coverage record, so /status and the report cannot disagree about a review that judged only some candidates.
        state, reason = "completed", cov_reason
    # model_calls/charged_tokens are what status shows (every attempt's reviews); attempt_* is what this attempt
    # dispatched itself, the part a restart must restore from (the reloaded reviews were restored from their own rows)
    usage = {"model_calls": used_calls, "charged_tokens": used_tokens, "budget_stopped": budget.stopped,
             "attempt_calls": fresh_calls, "attempt_tokens": fresh_tokens}
    _record_run(engine, job, "", "", "", "", {}, state, now, rid, reason, usage, ended=True)
    # every distinct cause, in the order met, so a mixed failure is not reduced to whichever came first
    why = ", ".join(dict.fromkeys(reasons)) or "unknown"
    limits_text = [f"{REVIEWER_ID}: {unreviewed} of {len(todo)} candidate(s) were not reviewed ({why}); "
                   "the deterministic decisions stand"] if unreviewed else []
    record = AgentRecord(REVIEWER_ID, state, reason, cov_state, used_calls, used_tokens, len(todo), reviewed, [], cov_reason)
    return final, [record], limits_text, bool(unreviewed), cancelled
