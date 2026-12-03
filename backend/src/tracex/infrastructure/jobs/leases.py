"""Durable job leases with fencing (SEC-009, TEST-004).

``lease_generation`` increases on every claim. Every write that belongs to a claimed job re-checks the
generation under a row lock inside the same transaction; an expired worker therefore cannot overwrite
its successor, and a duplicate publication cannot happen.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import Connection, text


class StaleLease(Exception):
    """The caller no longer holds the current lease for this job."""


# A job that kills its worker before finishing is reclaimed when the lease expires, and nothing else stops it
# coming back for ever. The cap counts claims, so a job that reaches it is failed instead of being handed out
# again. It is a worker invariant rather than a product limit, which is why it is not in configs/limits.json.
MAX_ATTEMPTS = 3


@dataclass(frozen=True)
class ClaimedJob:
    job_id: uuid.UUID
    project_id: uuid.UUID
    run_id: uuid.UUID
    generation: int
    attempt: int


def claim_next(conn: Connection, worker_id: str, now: datetime, lease_seconds: int,
               max_attempts: int = MAX_ATTEMPTS) -> ClaimedJob | None:
    row = conn.execute(
        text(
            "SELECT id, project_id, run_id, lease_generation, attempt, state FROM jobs "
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
    if attempt >= max_attempts:
        # The job has used every attempt it is allowed. Failing it here, in the claim's transaction, is what
        # stops the loop: the job leaves the queue and the run stops looking queued while nothing runs it.
        conn.execute(text("UPDATE jobs SET state='failed', lease_until=NULL WHERE id=:id"), {"id": row.id})
        conn.execute(
            text("UPDATE review_runs SET state='failed', ended_at=:n, updated_at=:n "
                 "WHERE id=:r AND ended_at IS NULL"),
            {"n": now, "r": row.run_id},
        )
        conn.execute(
            text("UPDATE stage_runs SET state='failed', reason='internal_error', ended_at=:n, updated_at=:n "
                 "WHERE project_id=:p AND run_id=:r AND state IN ('queued','running')"),
            {"n": now, "p": row.project_id, "r": row.run_id},
        )
        return None
    conn.execute(
        text(
            "UPDATE jobs SET state='leased', lease_generation=:g, lease_until=:u, heartbeat_at=:now, "
            "leased_by=:w, attempt=:a WHERE id=:id"
        ),
        {"g": gen, "u": now + timedelta(seconds=lease_seconds), "now": now, "w": worker_id, "a": attempt, "id": row.id},
    )
    return ClaimedJob(row.id, row.project_id, row.run_id, gen, attempt)


def require_current(conn: Connection, job: ClaimedJob) -> None:
    """Lock the job row and verify this worker still owns the newest generation."""
    row = conn.execute(
        text("SELECT lease_generation, state FROM jobs WHERE id=:id FOR UPDATE"), {"id": job.job_id}
    ).first()
    if row is None or row.state != "leased" or row.lease_generation != job.generation:
        raise StaleLease(f"job {job.job_id} generation {job.generation} is no longer current")


def heartbeat(conn: Connection, job: ClaimedJob, now: datetime, lease_seconds: int) -> None:
    require_current(conn, job)
    conn.execute(
        text("UPDATE jobs SET heartbeat_at=:now, lease_until=:u WHERE id=:id"),
        {"now": now, "u": now + timedelta(seconds=lease_seconds), "id": job.job_id},
    )


def finish(conn: Connection, job: ClaimedJob, state: str) -> None:
    if state not in ("succeeded", "failed", "cancelled"):
        raise ValueError(state)
    require_current(conn, job)
    conn.execute(text("UPDATE jobs SET state=:s, lease_until=NULL WHERE id=:id"), {"s": state, "id": job.job_id})
