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


@dataclass(frozen=True)
class ClaimedJob:
    job_id: uuid.UUID
    project_id: uuid.UUID
    run_id: uuid.UUID
    generation: int
    attempt: int


def claim_next(conn: Connection, worker_id: str, now: datetime, lease_seconds: int) -> ClaimedJob | None:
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
