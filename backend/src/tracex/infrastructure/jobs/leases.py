"""Durable job leases with fencing (SEC-009, TEST-004).

``lease_generation`` increases on every claim. Every write that belongs to a claimed job re-checks the
generation under a row lock inside the same transaction; an expired worker therefore cannot overwrite
its successor, and a duplicate publication cannot happen.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Connection, text


class StaleLease(Exception):
    """The caller no longer holds the current lease for this job.

    ``job_id`` is the job the refusal was about, where the raiser knew it. The worker's loop catches this to say which
    run lost its claim, and by the time it does, the per-job log context has been cleared, so the id has to travel on
    the exception or the line names no run at all.
    """

    def __init__(self, message: str, job_id: uuid.UUID | None = None) -> None:
        super().__init__(message)
        self.job_id = job_id


# A job that kills its worker before finishing is reclaimed when the lease expires, and nothing else stops it
# coming back for ever. ``jobs.attempt`` starts at 1 and counts the claims made, so the cap is the number of times a
# job may be handed out: attempt 1, 2 and 3 run, and the claim that would be the fourth is refused and the job is
# failed instead. It is a worker invariant rather than a product limit, which is why it is not in configs/limits.json.
MAX_ATTEMPTS = 3


@dataclass(frozen=True)
class Exhausted:
    """A job that has used every attempt it is allowed.

    Nothing is written for it here. The queue only says what it found; closing the job, its run and its stages is the
    caller's work, in the transaction that made this claim, so the three can never disagree about a job that will not
    run again. :func:`tracex.engine.run.abandon` is that caller.
    """

    job_id: uuid.UUID
    project_id: uuid.UUID
    run_id: uuid.UUID


@dataclass(frozen=True)
class ClaimedJob:
    job_id: uuid.UUID
    project_id: uuid.UUID
    run_id: uuid.UUID
    generation: int
    attempt: int
    #: When the job was put in the queue, which is when its row was written. A reclaimed job keeps it, so the age of a
    #: job is the time it has been waiting, not the time since its last claim.
    queued_at: datetime
    #: The API request id that created the job, when there was one. For the log only; nothing decides on it.
    origin_request_id: str | None = None


def renewal_interval(lease_seconds: int, heartbeat_stale_seconds: int) -> float:
    """How often a worker renews its claim: a third of the shorter of the two bounds.

    ``lease_seconds`` is how long a claim survives without renewal and ``heartbeat_stale_seconds`` is the age at which a
    heartbeat stops being believable. Renewing at a third of the shorter one keeps a live worker's heartbeat inside both
    bounds whatever they are configured to, so a slow renewal can never read as a dead worker.
    """
    return max(1.0, min(lease_seconds, heartbeat_stale_seconds) / 3)


def claim_next(conn: Connection, worker_id: str, now: datetime, lease_seconds: int,
               max_attempts: int = MAX_ATTEMPTS) -> ClaimedJob | Exhausted | None:
    row = conn.execute(
        text(
            "SELECT id, project_id, run_id, lease_generation, attempt, state, created_at, request_id FROM jobs "
            "WHERE state = 'queued' OR (state = 'leased' AND lease_until < :now) "
            "ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED"
        ),
        {"now": now},
    ).first()
    if row is None:
        return None
    reclaim = row.state == "leased"
    gen = row.lease_generation + 1
    attempt = row.attempt + (1 if reclaim else 0)
    if attempt > max_attempts:
        # The job has used every attempt it is allowed. The caller closes it, in this same transaction, so the job
        # leaves the queue, the run stops looking queued and its stages stop looking unfinished all at once.
        return Exhausted(job_id=row.id, project_id=row.project_id, run_id=row.run_id)
    conn.execute(
        text(
            "UPDATE jobs SET state='leased', lease_generation=:g, lease_until=:u, heartbeat_at=:now, "
            "leased_by=:w, attempt=:a WHERE id=:id"
        ),
        {"g": gen, "u": now + timedelta(seconds=lease_seconds), "now": now, "w": worker_id, "a": attempt, "id": row.id},
    )
    return ClaimedJob(row.id, row.project_id, row.run_id, gen, attempt, row.created_at, row.request_id)


def require_current(conn: Connection, job: ClaimedJob | None) -> None:
    """Lock the job row and verify this worker still owns the newest generation.

    A caller that holds no claim gets :class:`StaleLease`, the same answer a worker that lost its generation gets. A
    claim of ``None`` (``claim_next`` found nothing, or a caller passed on a claim it never made) used to fail later as
    ``AttributeError: 'NoneType' object has no attribute 'job_id'``, which named neither the job nor the reason; there
    is no generation to be current, so every write that needs one is refused here, before anything is written.
    """
    if job is None:
        raise StaleLease("no claimed job: nothing to fence")
    row = conn.execute(
        text("SELECT lease_generation, state FROM jobs WHERE id=:id FOR UPDATE"), {"id": job.job_id}
    ).first()
    if row is None or row.state != "leased" or row.lease_generation != job.generation:
        raise StaleLease(f"job {job.job_id} generation {job.generation} is no longer current", job_id=job.job_id)


def heartbeat(conn: Connection, job: ClaimedJob, now: datetime, lease_seconds: int) -> None:
    require_current(conn, job)
    conn.execute(
        text("UPDATE jobs SET heartbeat_at=:now, lease_until=:u WHERE id=:id"),
        {"now": now, "u": now + timedelta(seconds=lease_seconds), "id": job.job_id},
    )


def cancel_for_run(conn: Connection, project_id: Any, run_id: Any) -> None:
    """Cancel the job a cancelled run was queued or leased under, in the transaction that cancels the run.

    A queued job that is cancelled is never claimable: :func:`claim_next` takes ``queued`` rows and expired ``leased``
    ones only, so the row leaves the queue without a sweeper and without a claim being spent on it.

    A job a worker already holds is cancelled too, and that makes the worker's own completion a no-op rather than a
    second write: every write that belongs to a claim goes through :func:`require_current`, which refuses a row that is
    no longer ``leased``, so the ending the worker would write is the ending this transaction already wrote.
    """
    conn.execute(text("UPDATE jobs SET state='cancelled', lease_until=NULL "
                      "WHERE project_id=:p AND run_id=:r AND state IN ('queued','leased')"),
                 {"p": project_id, "r": run_id})


def cancel_for_project(conn: Connection, project_id: Any, now: datetime) -> None:
    """Cancel every job a project has queued or leased, in the transaction that moves the project.

    Deleting a project carried its own copy of this statement, in ``modules/projects/service.py``: the same
    ``state IN ('queued','leased')``, the same ``lease_until=NULL``, and its own ``updated_at``. A copy is how a change
    reaches one caller and not the other, which is exactly what the ``agent_runs`` close did before it was made one
    function. This is the statement once, beside :func:`cancel_for_run`, which is the same write for one run.
    """
    conn.execute(text("UPDATE jobs SET state='cancelled', lease_until=NULL, updated_at=:n "
                      "WHERE project_id=:p AND state IN ('queued','leased')"), {"n": now, "p": project_id})


def fail_by_id(conn: Connection, job_id: Any) -> None:
    """Close a job that will never run again, by its id, in the transaction that decided so.

    The exhausted-job path has no claim to check: the claim it is looking at is the one that ran out of attempts, and
    the row is being closed by the process that made the last attempt.
    """
    conn.execute(text("UPDATE jobs SET state='failed', lease_until=NULL WHERE id=:id"), {"id": job_id})


def finish(conn: Connection, job: ClaimedJob, state: str) -> None:
    if state not in ("succeeded", "failed", "cancelled"):
        raise ValueError(state)
    require_current(conn, job)
    conn.execute(text("UPDATE jobs SET state=:s, lease_until=NULL WHERE id=:id"), {"s": state, "id": job.job_id})
