"""Stage vocabulary, and the only writers of ``stage_runs`` and ``agent_runs``.

The stage list is fixed for R1.5 and its ids are stored in ``stage_runs.stage_id``. Every row of that table is created,
moved or closed from here: the API queues the stages when a scan is created and cancels them when the scan is
cancelled, and the worker moves them through their states and closes them on failure. Keeping the vocabulary and the
writes in one module is what stops the two sides from disagreeing about what a stage is, which states it may leave, and
what happens to the stages after a failure.

The agent rows are here for the same reason. A unit of model work gets one row per (run, unit, attempt), and its outcome
is committed with an immutable checkpoint in the same fenced transaction; that rule used to live in the analysis stage,
which made that stage a second engine writing the run's bookkeeping. It is one rule with one home now, and the stages
that dispatch model work call it instead of keeping their own copy.

The API and the worker run in different processes and reach this module through the same functions, so a change to
stage behaviour is made once. Presentation (labels, messages, the view a customer sees) stays in
:mod:`tracex.modules.reviews.status`.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, Engine, text

# ``recovery`` is imported inside the two functions that need it: it reads this module's stage vocabulary at
# import time (``UNIT_STATIC_ANALYSIS``), so a module-level import here would close the cycle.
from tracex.infrastructure.jobs import leases
from tracex.intelligence.agents.contracts import AgentCandidate, Interpretation, ReviewerOutput, SpecialistOutput
from tracex.intelligence.agents.runtime import TaskOutcome
from tracex.intelligence.models.budget import ReviewBudget
from tracex.intelligence.models.contracts import StaticFallback

# Fixed R1 source-review stages, in order. The ids are stored in stage_runs.stage_id.
# The stage ids as names, so no other module spells one as a string literal.
INGEST = "ingest"
STATIC_ANALYSIS = "static_analysis"
SPECIALIST_ANALYSIS = "specialist_analysis"
VALIDATION = "validation"
REPORT = "report"
STAGES: tuple[tuple[str, str], ...] = (
    (INGEST, "Prepare source"),
    (STATIC_ANALYSIS, "Static analysis"),
    (SPECIALIST_ANALYSIS, "Specialist analysis"),
    (VALIDATION, "Validating findings"),
    (REPORT, "Publish report"),
)
STAGE_IDS = tuple(s for s, _ in STAGES)
STAGE_LABELS = dict(STAGES)
# Stage states: the persisted vocabulary (schema STAGE_STATES), shown as it is.
STAGE_STATES = ("queued", "running", "completed", "skipped", "failed", "cancelled")
TERMINAL_STAGE_STATES = ("completed", "skipped", "failed", "cancelled")

# What a stage may become, from where. A stage is created `queued`, it runs, and it ends once. The table governs open
# stages, and :func:`move` refuses what it does not allow instead of quietly doing nothing, which is what a caller that
# had lost track of a run used to look like.
#
# | from    | to                                     | actor    | fence                         | effect                       |
# | queued  | running, completed, skipped, failed,   | worker   | the claim, in its transaction | started_at on `running`; a   |
# |         | cancelled                              |          |                               | one-transaction stage ends   |
# | running | completed, skipped, failed, cancelled  | worker   | the claim, in its transaction | ended_at set, reason recorded|
# | an end  | itself, or running                     | either   | the same one                  | nothing: the first end stands|
# | an end  | anything else                          | none     | n/a                           | refused                      |
#
# Two moves are settled before the table is consulted, because neither is a transition. Sending a stage to the state it
# is already in writes nothing: that is a retried write, or an attempt re-entering a stage it has just started. Sending a
# finished stage to `running` writes nothing either: that is a resumed attempt carrying on past work an earlier attempt
# already committed, and the row keeps the ending it has. Sending a finished stage anywhere else is refused. This is why
# every end state shows an empty set below: an end never moves, it is only ever re-entered.
#
# `queued` may go straight to `completed` because the report stage is written in the transaction that publishes it: it
# never has an interval in which it is running, and giving it one would change what the status view shows for a
# finished scan. The moves the table refuses are the ones that mean a caller is wrong: going backwards, and rewriting a
# stage that has already ended.
#
# Both writers reach the rule: the API cancels a run's open stages when its owner stops the run, and the worker moves
# them as it works. A stage move emits no audit event; what a customer sees is the status view derived from these rows
# (:mod:`tracex.modules.reviews.status`), and the audit trail records the actions that caused a move, not the row.
STAGE_TRANSITIONS: dict[str, frozenset[str]] = {
    "queued": frozenset({"running", "completed", "skipped", "failed", "cancelled"}),
    "running": frozenset({"completed", "skipped", "failed", "cancelled"}),
    "completed": frozenset(),
    "skipped": frozenset(),
    "failed": frozenset(),
    "cancelled": frozenset(),
}


class IllegalTransition(RuntimeError):
    """A caller asked a stage to move somewhere its state does not allow.

    Not a domain error: no request can cause one. It means the code driving a run disagrees with the row, and the right
    answer is to stop before writing a state nobody meant.
    """


def queue(c: Connection, project_id: Any, run_id: Any) -> None:
    """Create every stage as queued, when a scan is created.

    A plain insert: at creation there are no stage rows yet, so a duplicate would be a bug worth failing on rather
    than swallowing. Runs created before stage rows existed go through :func:`ensure` instead.
    """
    for stage_id in STAGE_IDS:  # every stage is visible as queued from the moment the scan exists
        c.execute(text("INSERT INTO stage_runs(project_id,run_id,stage_id,state) VALUES (:p,:r,:g,'queued')"),
                  {"p": project_id, "r": run_id, "g": stage_id})


def ensure(c: Connection, project_id: Any, run_id: Any) -> None:
    """Give a run the stages it is missing, for runs created before stage rows existed or inserted directly by a test."""
    for stage_id in STAGE_IDS:
        c.execute(
            text("INSERT INTO stage_runs(project_id,run_id,stage_id,state) VALUES (:p,:r,:g,'queued') "
                 "ON CONFLICT (project_id,run_id,stage_id,attempt) DO NOTHING"),
            {"p": project_id, "r": run_id, "g": stage_id})


def move(c: Connection, project_id: Any, run_id: Any, stage_id: str, state: str, now: datetime,
         reason: str | None = None) -> None:
    """Move one stage row, through an allowed transition only.

    A stage that has not finished moves when :data:`STAGE_TRANSITIONS` allows it. A stage that has finished is never
    rewritten: sending it to the state it is already in does nothing, so a retry is safe, and sending it anywhere else
    raises, because that is a caller disagreeing with the row. A run with no row for the stage has nothing to move;
    :func:`ensure` is what creates the rows.
    """
    if stage_id not in STAGE_IDS:
        raise IllegalTransition(f"unknown stage {stage_id!r}")
    if state not in STAGE_STATES:
        raise IllegalTransition(f"unknown stage state {state!r}")
    current = list(c.execute(
        text("SELECT state FROM stage_runs WHERE project_id=:p AND run_id=:r AND stage_id=:g"),
        {"p": project_id, "r": run_id, "g": stage_id}).scalars())
    if not current:
        return
    if all(was == state for was in current):
        return  # already where it is being sent: a retried write, or an attempt re-entering a stage it just started
    open_states = [was for was in current if was not in TERMINAL_STAGE_STATES]
    if not open_states:
        if state == "running":
            # A resumed attempt re-enters a stage whose work an earlier attempt already committed. The row keeps the
            # ending it has and this attempt carries on past it; there is nothing to reopen and nothing to rewrite.
            return
        raise IllegalTransition(
            f"stage {stage_id!r} finished as {sorted(set(current))} and cannot move to {state!r}")
    for was in open_states:
        if state not in STAGE_TRANSITIONS[was]:
            raise IllegalTransition(f"stage {stage_id!r} cannot move from {was!r} to {state!r}")
    terminal = state in TERMINAL_STAGE_STATES
    c.execute(
        text("UPDATE stage_runs SET state=:s, reason=:re, started_at=CASE WHEN :s IN ('queued') THEN started_at "
             "ELSE COALESCE(started_at,:n) END, ended_at=CASE WHEN :t THEN :n ELSE ended_at END, updated_at=:n "
             "WHERE project_id=:p AND run_id=:r AND stage_id=:g AND state IN ('queued','running')"),
        {"s": state, "re": reason, "n": now, "t": terminal, "p": project_id, "r": run_id, "g": stage_id})


def cancel_open(c: Connection, project_id: Any, run_id: Any, now: datetime) -> None:
    """Cancel every stage that has not finished: nothing is left queued or running after a cancel."""
    c.execute(
        text("UPDATE stage_runs SET state='cancelled', ended_at=:n, updated_at=:n "
             "WHERE project_id=:p AND run_id=:r AND state IN ('queued','running')"),
        {"n": now, "p": project_id, "r": run_id})


def fail_open(c: Connection, project_id: Any, run_id: Any, now: datetime,
              reason: str = "internal_error") -> None:
    """Fail every stage that has not finished, when the run can go no further.

    The job-side counterpart of :func:`cancel_open`: a job that has used every attempt it is allowed stops where it
    is, and the stages it never reached say they failed instead of staying queued for ever. A stage that already
    finished is not rewritten.
    """
    c.execute(
        text("UPDATE stage_runs SET state='failed', reason=:re, ended_at=:n, updated_at=:n "
             "WHERE project_id=:p AND run_id=:r AND state IN ('queued','running')"),
        {"re": reason, "n": now, "p": project_id, "r": run_id})


def fail_and_skip(c: Connection, project_id: Any, run_id: Any, failed_stage: str, now: datetime,
                  reason: str | None) -> None:
    """Fail the stage that broke and skip every later one, so the run says what was not attempted.

    A stage that has already ended is left exactly as it ended. That is the resumed-attempt case: a checkpoint
    mismatch is found in a stage an earlier attempt had already completed, so the stage genuinely completed and what
    failed is this attempt, which the run carries. Rewriting that stage is the one move the table refuses, and the
    refusal is right - but it must not become the answer, because this runs inside the caller's failure transaction:
    an exception here rolls back the run's own failed state and turns the verdict into a crash escaping the pipeline.
    Before the table existed this move was a silent no-op, which is why the old code only appeared to work.
    """
    already_ended = c.execute(
        text("SELECT state FROM stage_runs WHERE project_id=:p AND run_id=:r AND stage_id=:g"),
        {"p": project_id, "r": run_id, "g": failed_stage}).scalar()
    if already_ended not in TERMINAL_STAGE_STATES:
        move(c, project_id, run_id, failed_stage, "failed", now, reason)
    for stage_id in STAGE_IDS[STAGE_IDS.index(failed_stage) + 1:]:
        move(c, project_id, run_id, stage_id, "skipped", now, "upstream_failed")


def skip_open(c: Connection, project_id: Any, run_id: Any, now: datetime, reason: str) -> None:
    """Skip every stage that has not finished.

    The backstop after a failure: whatever is still queued or running when a run ends is skipped, so a terminal run
    never shows work that is waiting. A stage that already finished keeps its own ending and is left alone.
    """
    open_ids = set(c.execute(
        text("SELECT stage_id FROM stage_runs WHERE project_id=:p AND run_id=:r AND state IN ('queued','running')"),
        {"p": project_id, "r": run_id}).scalars())
    for stage_id in STAGE_IDS:
        if stage_id in open_ids:
            move(c, project_id, run_id, stage_id, "skipped", now, reason)


def rows(c: Connection, project_id: Any, run_id: Any) -> list[Any]:
    """The stage rows of a run, in the fixed stage order, for the status view."""
    found = c.execute(text("SELECT stage_id,state,reason,started_at,ended_at FROM stage_runs "
                           "WHERE project_id=:p AND run_id=:r"), {"p": project_id, "r": run_id}).all()
    order = {stage_id: n for n, stage_id in enumerate(STAGE_IDS)}
    return sorted(found, key=lambda row: order.get(row.stage_id, len(order)))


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

def record_agent_run(engine: Engine, job: leases.ClaimedJob, stage_id: str, agent: str, task_key: str, version: str,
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
    from tracex.engine import recovery  # imported here, see the note above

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
                    now: datetime, row_id: uuid.UUID | None) -> None:
    """Finish a unit: its row state and usage, and an immutable checkpoint, in one fenced transaction (H1).

    A cancel that landed during the call wins over the outcome, so nothing is committed for a cancelled run.
    """
    from tracex.engine import recovery  # imported here, see the note above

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
        recovery.write(c, job, unit, recovery.digest_of(ref),
                       {"outcome": _outcome_payload(outcome), "row": str(row_id) if row_id else None})
