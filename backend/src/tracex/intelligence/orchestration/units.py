"""D6: model work units of a review, with persisted activity, a static fallback and fenced resume.

One model unit is one bounded piece of model judgment inside a review: a specialist dispatch, and later
the conditional reviewer's calls. D5 owns which units exist and what they ask; this module owns what a
review does with any unit it is handed:

* **Persisted activity.** Every dispatch is one ``agent_runs`` row per attempt (unit id, attempt,
  profile label, budget limits, state, safe reason, usage), written before the call and moved to a
  terminal state in the same fenced transaction that records the outcome. Reload reads the same rows,
  so the activity a customer sees is the activity the run recorded (TRX-05).
* **Static fallback.** An outage answer from the gateway already carries its marked ``StaticFallback``
  (D4). The unit records it, preserves every deterministic observation, and the review finishes
  partial with coverage naming the unit that did not run - never an exception, never an empty result,
  never a silent retry loop (Blueprint 04: "abstain and preserve deterministic observations").
* **Resume.** A committed unit is never re-dispatched: its checkpoint names the committed
  ``agent_runs`` row, and a resuming attempt reloads the recorded outcome after verifying it. A unit
  whose attempt died mid-call left a ``running`` row from a dead generation and is dispatched again
  under a new attempt with the same stable request id, so provider accounting reconciles.

The unit's ``execute`` callable is the whole seam to the model layer: it receives the review's shared
``ReviewBudget`` and the stable request id and returns the gateway's typed ``GenerationResponse``.
This module never sees a connection, a secret or a prompt, and never raises a provider error upward:
typed answers are recorded, a cancel ends the run as cancelled, and only a fault in our own code
propagates, after marking the unit failed with ``internal_error``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast

from sqlalchemy import Connection, Engine, text

from tracex.infrastructure.jobs import leases
from tracex.intelligence.models.budget import ReviewBudget
from tracex.intelligence.models.contracts import (
    GATEWAY_ERROR_MESSAGES,
    OUTAGE_CODES,
    ErrorCode,
    GenerationResponse,
    OutageCode,
    StaticFallback,
)
from tracex.intelligence.models.gateway import ModelUsageRecord
from tracex.modules.model_connections.usage import ModelUsageWriter, UsageScope
from tracex.modules.reviews import recovery
from tracex.modules.reviews.recovery import RunCancelled

log = logging.getLogger(__name__)

#: Unit ids in run_checkpoints / coverage check_ids carry this prefix, so a model unit can never be
#: mistaken for a deterministic capability or a stage.
UNIT_PREFIX = "specialist:"


@dataclass(frozen=True)
class ModelUnit:
    """One bounded piece of model judgment the review should dispatch.

    ``key`` is the stable unit id inside the run (activity, coverage and checkpoints hang off it).
    ``profile`` is the profile version label recorded on the activity row (TRX-05's "agent names").
    ``required`` is the plan's required/optional flag: it decides nothing here yet, because every
    outcome is recorded either way; it is carried so D5's planner semantics have one home.
    ``execute`` runs one logical request through the model gateway with the shared review budget and
    the usage sink for this attempt's activity row, so every dispatched call lands in ``model_usage``
    (one row per dispatched attempt, the rows a resumed attempt restores the budget from).
    """

    key: str
    profile: str
    required: bool
    execute: Callable[[ReviewBudget, uuid.UUID, Callable[[ModelUsageRecord], None]],
                      Coroutine[Any, Any, GenerationResponse]]


@dataclass(frozen=True)
class UnitOutcome:
    """What one unit left behind: its terminal activity state, safe reason and the fallback, if any."""

    key: str
    state: str  # completed | failed | cancelled
    reason: str | None  # a gateway ErrorCode, or None when the unit completed
    fallback: StaticFallback | None
    resumed: bool  # True when the outcome was reloaded from a committed checkpoint, not re-dispatched


def unit_checkpoint_id(key: str) -> str:
    return UNIT_PREFIX + key


#: The run's cancel check, under the name this module's callers already use. It is not defined here: the
#: implementation and the ``RunCancelled`` it raises are ``modules/reviews/recovery.py``'s, so the pipeline and the
#: model-unit runner share one check rather than two copies of the same statement.
_check_run_open = recovery.require_not_cancelled


def _fallback_of(response: GenerationResponse) -> StaticFallback | None:
    return response.fallback if response.error is not None and response.error.code in OUTAGE_CODES else None


def _classify(response: GenerationResponse) -> tuple[str, str | None, StaticFallback | None]:
    """Terminal activity state, safe reason code and fallback for one typed gateway answer."""
    if response.status == "completed":
        return "completed", None, None
    if response.status == "cancelled":
        return "cancelled", "cancelled", None
    code = response.error.code if response.error is not None else "provider_error"
    return "failed", code, _fallback_of(response)


def _coverage(state: str, reason: str | None) -> tuple[str, str | None]:
    """The coverage record for a terminal unit: what a customer is told ran, in fixed safe words."""
    if state == "completed":
        return "executed", None
    if reason in GATEWAY_ERROR_MESSAGES:
        message = GATEWAY_ERROR_MESSAGES[cast(ErrorCode, reason)][0]
    else:  # a reason this process did not produce still gets fixed safe words, never itself
        message = GATEWAY_ERROR_MESSAGES["provider_error"][0]
    return ("budget_limited" if reason == "budget_exceeded" else "failed"), message


def _usage_json(response: GenerationResponse, request_id: uuid.UUID, budget: ReviewBudget) -> str:
    return json.dumps({
        "request_id": str(request_id),
        # the hard-stop flag, so a restarted attempt restores it with the counters (M9)
        "budget_stopped": budget.stopped,
        "model_calls": response.model_calls,
        "charged_tokens": response.charged_tokens,
        # None means "not priced", never "free" - the same rule the gateway and the catalogue follow.
        "cost": str(response.cost) if response.cost is not None else None,
    }, sort_keys=True)


def _mark_cancelled(conn: Connection, job: leases.ClaimedJob, agent_run_id: Any, now: datetime) -> None:
    conn.execute(
        text("UPDATE agent_runs SET state='cancelled', updated_at=:n "
             "WHERE project_id=:p AND run_id=:r AND id=:a AND state IN ('queued','running')"),
        {"n": now, "p": job.project_id, "r": job.run_id, "a": agent_run_id},
    )


def run_model_unit(engine: Engine, job: leases.ClaimedJob, scope_id: Any, unit: ModelUnit,
                   budget: ReviewBudget, now: datetime, *, stage_id: str) -> UnitOutcome:
    """Dispatch one model unit, persist its activity and outcome, and never re-dispatch a committed one.

    Returns the recorded outcome for every typed gateway answer. Raises ``RunCancelled`` when the run
    was cancelled (before, during or after the call) and lets any other exception propagate after
    recording the unit as failed with ``internal_error``: a fault in our own code fails the run, it is
    never dressed up as a model outage.

    ``stage_id`` is the stage row the unit's activity is filed under. The caller names it, so this module does not
    import the stage vocabulary it does not own.
    """
    # One stable request id per (run, unit): a crashed attempt retried under a new lease reuses it, so
    # the gateway's duplicate guard and the model_usage rows reconcile across attempts.
    request_id = uuid.uuid5(uuid.NAMESPACE_OID, f"tracex:review-run:{job.run_id}:unit:{unit.key}")
    with engine.begin() as conn:
        leases.require_current(conn, job)
        _check_run_open(conn, job)
        checkpoint = recovery.committed(conn, job, unit_checkpoint_id(unit.key))
        if checkpoint is not None:
            row = conn.execute(
                text("SELECT id, state, reason, usage FROM agent_runs "
                     "WHERE project_id=:p AND run_id=:r AND unit_id=:u ORDER BY attempt DESC LIMIT 1"),
                {"p": job.project_id, "r": job.run_id, "u": unit.key},
            ).one()
            recorded = [[str(row.id), row.state, row.reason]]
            recovery.verify(checkpoint, recorded)  # committed state must be what the checkpoint recorded
            fallback = None
            if row.reason in OUTAGE_CODES:
                usage = row.usage or {}
                code = cast(OutageCode, row.reason)
                fallback = StaticFallback(reason=code, message=GATEWAY_ERROR_MESSAGES[code][0],
                                          model_calls=usage.get("model_calls", 0),
                                          charged_tokens=usage.get("charged_tokens", 0))
            return UnitOutcome(unit.key, row.state, row.reason, fallback, resumed=True)
        attempt = conn.execute(
            text("SELECT count(*) FROM agent_runs WHERE project_id=:p AND run_id=:r AND unit_id=:u"),
            {"p": job.project_id, "r": job.run_id, "u": unit.key},
        ).scalar_one() + 1
        # An attempt row left open belongs to a dead generation: this transaction is fenced, so its worker
        # can never commit again, and its recorded state must not keep saying "running" for ever.
        conn.execute(
            text("UPDATE agent_runs SET state='failed', reason='internal_error', updated_at=:n "
                 "WHERE project_id=:p AND run_id=:r AND unit_id=:u AND state IN ('queued','running')"),
            {"n": now, "p": job.project_id, "r": job.run_id, "u": unit.key},
        )
        agent_run_id = conn.execute(
            text("INSERT INTO agent_runs(project_id,run_id,stage_run_id,unit_id,attempt,profile_version,budget,state) "
                 "SELECT :p,:r,s.id,:u,:a,:pr,CAST(:b AS jsonb),'running' FROM stage_runs s "
                 "WHERE s.project_id=:p AND s.run_id=:r AND s.stage_id=:s RETURNING id"),
            {"p": job.project_id, "r": job.run_id, "s": stage_id, "u": unit.key, "a": attempt, "pr": unit.profile,
             "b": json.dumps({"call_limit": budget.call_limit, "token_limit": budget.token_limit,
                             # what a crash during this attempt's call is presumed to have charged: the per-call average
                             "restore_tokens": budget.token_limit // max(1, budget.call_limit)}, sort_keys=True)},
        ).scalar_one()
    # The usage sink is scoped to this attempt's activity row and writes outside the unit's commit
    # transaction: a dispatched call costs even when its outcome never commits, and the durable rows
    # are exactly what a resumed attempt restores the budget from.
    usage_sink = ModelUsageWriter(engine, UsageScope(job.project_id, job.run_id, agent_run_id))
    # The model call runs outside any database transaction (Blueprint 04: do not hold database
    # transactions during model or analyzer calls).
    try:
        response: GenerationResponse = asyncio.run(unit.execute(budget, request_id, usage_sink))
    except asyncio.CancelledError:
        with engine.begin() as conn:
            _mark_cancelled(conn, job, agent_run_id, now)
        raise
    except Exception as exc:
        # Our own fault, not a provider outcome: recorded by exception type only, then re-raised so the
        # run fails instead of publishing a partial report that hides a bug (D4's "a bug is not a key").
        log.error("model unit %s failed locally: %s", unit.key, type(exc).__name__)
        with engine.begin() as conn:
            leases.require_current(conn, job)
            conn.execute(
                text("UPDATE agent_runs SET state='failed', reason='internal_error', updated_at=:n "
                     "WHERE project_id=:p AND run_id=:r AND id=:a AND state IN ('queued','running')"),
                {"n": now, "p": job.project_id, "r": job.run_id, "a": agent_run_id},
            )
        raise
    state, reason, fallback = _classify(response)
    if state == "cancelled":
        with engine.begin() as conn:
            _mark_cancelled(conn, job, agent_run_id, now)
        raise RunCancelled()
    coverage_state, coverage_reason = _coverage(state, reason)
    try:
        with engine.begin() as conn:
            leases.require_current(conn, job)
            _check_run_open(conn, job)  # a cancel that landed during the call wins over the outcome
            conn.execute(
                text("UPDATE agent_runs SET state=:s, reason=:re, usage=CAST(:u AS jsonb), updated_at=:n "
                     "WHERE project_id=:p AND run_id=:r AND id=:a"),
                {"s": state, "re": reason, "u": _usage_json(response, request_id, budget), "n": now,
                 "p": job.project_id, "r": job.run_id, "a": agent_run_id},
            )
            conn.execute(
                text("INSERT INTO coverage_records(project_id,run_id,scope_id,check_id,state,reason,"
                     "eligible_count,reviewed_count) VALUES (:p,:r,:s,:k,:st,:re,0,0)"),
                {"p": job.project_id, "r": job.run_id, "s": scope_id, "k": unit_checkpoint_id(unit.key),
                 "st": coverage_state, "re": coverage_reason},
            )
            recovery.write(conn, job, unit_checkpoint_id(unit.key),
                           recovery.digest_of([[str(agent_run_id), state, reason]]))
    except RunCancelled:
        with engine.begin() as conn:
            _mark_cancelled(conn, job, agent_run_id, now)
        raise
    return UnitOutcome(unit.key, state, reason, fallback, resumed=False)
