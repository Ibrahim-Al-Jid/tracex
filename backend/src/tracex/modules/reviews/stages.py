"""The stage vocabulary and the only writers of ``stage_runs``.

The stage list is fixed for R1.5 and its ids are stored in ``stage_runs.stage_id``. Every row of that table is created,
moved or closed from here: the API queues the stages when a scan is created and cancels them when the scan is
cancelled, and the worker moves them through their states and closes them on failure. Keeping the vocabulary and the
writes in one module is what stops the two sides from disagreeing about what a stage is, which states it may leave, and
what happens to the stages after a failure.

The module lives with the review feature because both sides read it: the API process reaches it through the status
view and the scan service, the worker through the engine. It imports nothing from the engine or the agents, which is
what lets a feature module use it without depending on the driver. Presentation (labels, messages, the view a customer
sees) stays in :mod:`tracex.modules.reviews.status`. The agent rows are the engine's own bookkeeping and stay in
:mod:`tracex.engine.state`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Connection, text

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
        c.execute(text("INSERT INTO stage_runs(project_id,run_id,stage_id,state,attempt) "
                       "SELECT :p,:r,:g,'queued',attempt FROM review_runs WHERE id=:r AND project_id=:p"),
                  {"p": project_id, "r": run_id, "g": stage_id})


def ensure(c: Connection, project_id: Any, run_id: Any) -> None:
    """Give a run the stages it is missing, for runs created before stage rows existed or inserted directly by a test."""
    for stage_id in STAGE_IDS:
        c.execute(
            text("INSERT INTO stage_runs(project_id,run_id,stage_id,state,attempt) "
                 "SELECT :p,:r,:g,'queued',attempt FROM review_runs WHERE id=:r AND project_id=:p "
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
    # Scoped to the attempt the run is on. Without the predicate every row for the stage moved, which is invisible
    # while one attempt exists and rewrites two rows in place the moment a second does (UNC-05, IMP-42).
    attempt = c.execute(text("SELECT attempt FROM review_runs WHERE id=:r AND project_id=:p"),
                        {"p": project_id, "r": run_id}).scalar()
    if attempt is None:
        return  # no run row: there is nothing to move, which is the same answer as a run with no stage row
    current = list(c.execute(
        text("SELECT state FROM stage_runs WHERE project_id=:p AND run_id=:r AND stage_id=:g AND attempt=:a"),
        {"p": project_id, "r": run_id, "g": stage_id, "a": attempt}).scalars())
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
             "WHERE project_id=:p AND run_id=:r AND stage_id=:g AND attempt=:a AND state IN ('queued','running')"),
        {"s": state, "re": reason, "n": now, "t": terminal, "p": project_id, "r": run_id, "g": stage_id,
         "a": attempt})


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


def stage_run_id(c: Connection, project_id: Any, run_id: Any, stage_id: str) -> Any:
    """The row id of one stage of a run, for a caller that files something under it."""
    return c.execute(text("SELECT id FROM stage_runs WHERE project_id=:p AND run_id=:r AND stage_id=:s"),
                     {"p": project_id, "r": run_id, "s": stage_id}).scalar_one()


def rows(c: Connection, project_id: Any, run_id: Any) -> list[Any]:
    """The stage rows of a run, in the fixed stage order, for the status view."""
    found = c.execute(text("SELECT stage_id,state,reason,started_at,ended_at FROM stage_runs "
                           "WHERE project_id=:p AND run_id=:r"), {"p": project_id, "r": run_id}).all()
    order = {stage_id: n for n, stage_id in enumerate(STAGE_IDS)}
    return sorted(found, key=lambda row: order.get(row.stage_id, len(order)))
