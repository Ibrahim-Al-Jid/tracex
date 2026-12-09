"""D6: committed checkpoints and fenced resume for one review run (Blueprint 04).

A run is a sequence of work units (today the deterministic ``static_analysis`` unit; model units from
R1.5 plug in through ``intelligence/orchestration/units.py``). When a unit's durable outputs are
committed, the same fenced transaction writes one ``run_checkpoints`` row naming the unit, the lease
generation that committed it and a ``state_ref`` digest of what was committed. Rows are immutable
attempt records (migration 0015): a committed checkpoint is never rewritten, a new attempt appends a
row under its own generation.

After a crash the new lease resumes from committed checkpoints only: a unit with a committed
checkpoint is not re-executed, its committed rows are verified against the recorded digest and
reloaded, and a unit without one runs from the beginning. A checkpoint whose committed rows no longer
match its digest is corruption, not a cache miss: the run fails loudly instead of silently redoing or
trusting the work.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, text

from tracex.infrastructure.jobs import leases
from tracex.engine import state as stage_state

log = logging.getLogger(__name__)

#: Unit ids stored in ``run_checkpoints.stage_id`` (the physical schema named the column before the
#: unit vocabulary existed). Specialist units carry ``specialist:<key>`` from the orchestration module.
UNIT_STATIC_ANALYSIS = stage_state.STATIC_ANALYSIS

REF_VERSION = "v1"


class RunCancelled(Exception):
    """The run was cancelled; shared by the pipeline and the model-unit runner so a cancel is one event."""


def require_not_cancelled(conn: Connection, job: leases.ClaimedJob) -> None:
    """Refuse to go on with a run its owner has stopped.

    Read under ``FOR UPDATE`` so the answer cannot go stale between the check and the writes that follow it in the
    same transaction: a stop that lands first is seen, and a stop that lands after this commits is seen by the next
    fenced write instead.

    This module owns the check and the ``RunCancelled`` it raises. The model-unit runner imports it under the name
    ``_check_run_open``, which its own callers already use, so a cancel stays one event with one implementation.
    """
    state = conn.execute(text("SELECT state FROM review_runs WHERE id=:r FOR UPDATE"), {"r": job.run_id}).scalar_one()
    if state == "cancelled":
        raise RunCancelled()


class CheckpointMismatch(Exception):
    """A committed checkpoint's rows no longer match the digest it recorded. Fail the run, never guess."""


@dataclass(frozen=True)
class Checkpoint:
    unit_id: str
    generation: int
    state_ref: str
    payload: dict[str, Any] | None


def committed(conn: Connection, job: leases.ClaimedJob, unit_id: str) -> Checkpoint | None:
    """The newest committed checkpoint for one unit of this run, or None when the unit never committed."""
    row = conn.execute(
        text("SELECT stage_id, generation, state_ref, payload FROM run_checkpoints "
             "WHERE project_id=:p AND run_id=:r AND stage_id=:u ORDER BY generation DESC LIMIT 1"),
        {"p": job.project_id, "r": job.run_id, "u": unit_id},
    ).first()
    if row is None:
        return None
    return Checkpoint(row.stage_id, row.generation, row.state_ref, row.payload)


def write(conn: Connection, job: leases.ClaimedJob, unit_id: str, state_ref: str,
          payload: dict[str, Any] | None = None) -> None:
    """Commit one immutable checkpoint row for the unit, fenced by the caller's current lease.

    The caller holds the transaction that commits the unit's outputs and has already run
    ``leases.require_current`` in it, so the row can only name a generation that is still current.
    """
    conn.execute(
        text("INSERT INTO run_checkpoints(project_id,run_id,stage_id,generation,state_ref,payload) "
             "VALUES (:p,:r,:u,:g,:ref,CAST(:pl AS jsonb))"),
        {"p": job.project_id, "r": job.run_id, "u": unit_id, "g": job.generation,
         "ref": state_ref, "pl": json.dumps(payload) if payload is not None else None},
    )


def digest_of(rows: list[Any]) -> str:
    """The digest a ``state_ref`` carries: sha256 over the canonical JSON of the committed rows."""
    body = json.dumps(rows, sort_keys=True, separators=(",", ":"), default=str)
    return f"{REF_VERSION}:" + hashlib.sha256(body.encode()).hexdigest()


def verify(checkpoint: Checkpoint, rows: list[Any]) -> None:
    """Raise CheckpointMismatch when the reloaded committed rows do not match the recorded digest."""
    if checkpoint.state_ref != digest_of(rows):
        log.error("checkpoint mismatch for unit %s of run: committed state does not match its digest",
                  checkpoint.unit_id)
        raise CheckpointMismatch(checkpoint.unit_id)
