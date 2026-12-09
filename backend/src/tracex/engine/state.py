"""The engine's own bookkeeping: the only writers of ``agent_runs``.

A unit of model work gets one row per (run, unit, attempt), and its outcome is committed with an immutable checkpoint in
the same fenced transaction; that rule used to live in the analysis stage, which made that stage a second engine writing
the run's bookkeeping. It is one rule with one home now, and the stages that dispatch model work call it instead of
keeping their own copy.

The stage vocabulary and the writers of ``stage_runs`` are in :mod:`tracex.modules.reviews.stages`: the API reads and
writes those rows too, so they live with the feature and not here.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from sqlalchemy import Engine, text

from tracex.agents.contracts import AgentCandidate, Interpretation, SpecialistOutput
from tracex.agents.models.budget import ReviewBudget
from tracex.agents.models.contracts import StaticFallback
from tracex.agents.runtime import TaskOutcome
from tracex.engine import recovery
from tracex.infrastructure.jobs import leases
from tracex.modules.reviews.stages import SPECIALIST_ANALYSIS
from tracex.seam import ReviewerOutput

# ---------- agent_runs: one row per (run, unit, attempt), outcomes with an immutable checkpoint ----------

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

def usage_for(o: TaskOutcome, budget: ReviewBudget) -> dict[str, Any]:
    # ``budget_stopped`` is the hard-stop flag: a restarted attempt restores it, so a review that stopped stays stopped.
    return {"model_calls": o.model_calls, "charged_tokens": o.charged_tokens, "budget_stopped": budget.stopped}

def record_agent_run(engine: Engine, job: leases.ClaimedJob, stage_id: str, agent: str | None, task_key: str | None,
                version: str, budget: Mapping[str, int], state: str, now: datetime, run_id: uuid.UUID | None = None,
                reason: str | None = None, usage: Mapping[str, Any] | None = None, ended: bool = False,
                unit_id: str | None = None) -> uuid.UUID:
    """Insert or update one agent_runs row in its own fenced transaction. Never held open across a model call.

    An insert names its unit (``unit_id``, default one derived from the agent and task key) and takes the next attempt
    number of that unit; any row of the unit still open belongs to a dead generation and is closed first. The unique
    index on (run, unit, attempt) then refuses a duplicate that slips past.

    A model unit that is not a D5 agent task passes ``agent=None`` and ``task_key=None``: its row carries the unit id
    and the profile label, which is what the activity view reads, and no agent id it does not have.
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

def record_skip(engine: Engine, job: leases.ClaimedJob, agent: str, version: str, reason: str, now: datetime) -> None:
    """The row of a skipped specialist. One per run: a resumed attempt finds it there and adds nothing."""
    with engine.begin() as c:
        leases.require_current(c, job)
        stage = c.execute(text("SELECT id FROM stage_runs WHERE project_id=:p AND run_id=:r AND stage_id=:s"),
                          {"p": job.project_id, "r": job.run_id, "s": SPECIALIST_ANALYSIS}).scalar_one()
        c.execute(text("INSERT INTO agent_runs(project_id,run_id,stage_run_id,profile_version,budget,state,usage,agent_id,task_key,"
                       "reason,started_at,ended_at,unit_id,attempt) VALUES (:p,:r,:s,:v,'{}'::jsonb,'skipped','{}'::jsonb,:a,:k,"
                       ":re,:n,:n,:un,1) ON CONFLICT (run_id,unit_id,attempt) WHERE unit_id IS NOT NULL DO NOTHING"),
                  {"p": job.project_id, "r": job.run_id, "s": stage, "v": version, "a": agent, "k": f"{job.run_id}:{agent}",
                   "re": reason, "n": now, "un": f"d5:skip:{agent}"})

def load_committed(engine: Engine, job: leases.ClaimedJob, unit: str) -> tuple[TaskOutcome, uuid.UUID | None] | None:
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

def commit_outcome(engine: Engine, job: leases.ClaimedJob, unit: str, outcome: TaskOutcome, budget: ReviewBudget,
                    now: datetime, row_id: uuid.UUID | None, *, coverage: tuple[str, str | None] | None = None,
                    scope_id: Any = None) -> None:
    """Finish a unit: its row state and usage, and an immutable checkpoint, in one fenced transaction (H1).

    A cancel that landed during the call wins over the outcome, so nothing is committed for a cancelled run.

    ``coverage`` is the coverage record the unit owes, when it owes one: a model unit says what ran for a customer, and
    it is written in this transaction so the record and the checkpoint cannot disagree. D5 agent tasks write theirs
    through the report instead, which is why it is optional.
    """
    usage = usage_for(outcome, budget)
    with engine.begin() as c:
        leases.require_current(c, job)
        recovery.require_not_cancelled(c, job)  # a cancel that landed during the call wins over the outcome
        if row_id is not None:
            c.execute(text("UPDATE agent_runs SET state=:st, reason=:re, usage=CAST(:u AS jsonb), ended_at=:n, updated_at=:n "
                           "WHERE id=:i AND project_id=:p"),
                      {"st": outcome.state, "re": outcome.reason, "u": json.dumps(usage), "n": now, "i": row_id,
                       "p": job.project_id})
            ref: list[list[Any]] = [[str(row_id), outcome.state, outcome.reason, usage]]
        else:
            ref = [[unit, outcome.state, outcome.reason, outcome.model_calls, outcome.charged_tokens]]
        if coverage is not None:
            c.execute(
                text("INSERT INTO coverage_records(project_id,run_id,scope_id,check_id,state,reason,"
                     "eligible_count,reviewed_count) VALUES (:p,:r,:s,:k,:st,:re,0,0)"),
                {"p": job.project_id, "r": job.run_id, "s": scope_id, "k": unit, "st": coverage[0], "re": coverage[1]})
        recovery.write(c, job, unit, recovery.digest_of(ref),
                       {"outcome": _outcome_payload(outcome), "row": str(row_id) if row_id else None})


def cancel_agent_run(engine: Engine, job: leases.ClaimedJob, agent_run_id: uuid.UUID, now: datetime) -> None:
    """Record one attempt as cancelled. It is the attempt's own ending, so it is written even for a lost lease."""
    with engine.begin() as c:
        c.execute(
            text("UPDATE agent_runs SET state='cancelled', ended_at=:n, updated_at=:n "
                 "WHERE project_id=:p AND run_id=:r AND id=:a AND state IN ('queued','running')"),
            {"n": now, "p": job.project_id, "r": job.run_id, "a": agent_run_id})


def fail_agent_run(engine: Engine, job: leases.ClaimedJob, agent_run_id: uuid.UUID, now: datetime) -> None:
    """Record one attempt as a fault in our own code, in a fenced transaction, before the error is raised again."""
    with engine.begin() as c:
        leases.require_current(c, job)
        c.execute(
            text("UPDATE agent_runs SET state='failed', reason='internal_error', ended_at=:n, updated_at=:n "
                 "WHERE project_id=:p AND run_id=:r AND id=:a AND state IN ('queued','running')"),
            {"n": now, "p": job.project_id, "r": job.run_id, "a": agent_run_id})
