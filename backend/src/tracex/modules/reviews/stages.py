"""Stage vocabulary and the only writers of ``stage_runs``.

The stage list is fixed for R1.5 and its ids are stored in ``stage_runs.stage_id``. Every row of that table is created,
moved or closed from here: the API queues the stages when a scan is created and cancels them when the scan is
cancelled, and the worker moves them through their states and closes them on failure. Keeping the vocabulary and the
writes in one module is what stops the two sides from disagreeing about what a stage is, which states it may leave, and
what happens to the stages after a failure.

The API and the worker run in different processes and reach this module through the same functions, so a change to
stage behaviour is made once. Presentation (labels, messages, the view a customer sees) stays in
:mod:`tracex.modules.reviews.status`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Connection, text

# Fixed R1 source-review stages, in order. The ids are stored in stage_runs.stage_id.
STAGES: tuple[tuple[str, str], ...] = (
    ("ingest", "Prepare source"),
    ("static_analysis", "Static analysis"),
    ("specialist_analysis", "Specialist analysis"),
    ("validation", "Validating findings"),
    ("report", "Publish report"),
)
STAGE_IDS = tuple(s for s, _ in STAGES)
STAGE_LABELS = dict(STAGES)
# Stage states: the persisted vocabulary (schema STAGE_STATES), shown as it is.
STAGE_STATES = ("queued", "running", "completed", "skipped", "failed", "cancelled")
TERMINAL_STAGE_STATES = ("completed", "skipped", "failed", "cancelled")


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
    """Move one stage row. Only a stage that has not finished moves, so a finished stage is never rewritten."""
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
    """Fail the stage that broke and skip every later one, so the run says what was not attempted."""
    move(c, project_id, run_id, failed_stage, "failed", now, reason)
    for stage_id in STAGE_IDS[STAGE_IDS.index(failed_stage) + 1:]:
        move(c, project_id, run_id, stage_id, "skipped", now, "upstream_failed")


def rows(c: Connection, project_id: Any, run_id: Any) -> list[Any]:
    """The stage rows of a run, in the fixed stage order, for the status view."""
    found = c.execute(text("SELECT stage_id,state,reason,started_at,ended_at FROM stage_runs "
                           "WHERE project_id=:p AND run_id=:r"), {"p": project_id, "r": run_id}).all()
    order = {stage_id: n for n, stage_id in enumerate(STAGE_IDS)}
    return sorted(found, key=lambda row: order.get(row.stage_id, len(order)))
