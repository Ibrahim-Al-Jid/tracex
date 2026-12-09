"""D6: model work units of a review, dispatched on the engine's one resume rule.

One model unit is one bounded piece of model judgment inside a review: a specialist dispatch, and later the
conditional reviewer's calls. D5 owns which units exist and what they ask; this module owns what a review does with any
unit it is handed:

* **Persisted activity.** Every dispatch is one ``agent_runs`` row per attempt, written before the call and moved to a
  terminal state in the same fenced transaction that records the outcome. Reload reads the same rows, so the activity a
  customer sees is the activity the run recorded (TRX-05).
* **Static fallback.** An outage answer from the gateway already carries its marked ``StaticFallback`` (D4). The unit
  records it, preserves every deterministic observation, and the review finishes partial with coverage naming the unit
  that did not run: never an exception, never an empty result, never a silent retry loop (Blueprint 04: "abstain and
  preserve deterministic observations").
* **Resume, on the same rule as every other unit of work.** A committed unit is never re-dispatched: its checkpoint
  names the committed ``agent_runs`` row, and a resuming attempt reloads the recorded outcome after verifying it. A unit
  whose attempt died mid-call left a ``running`` row from a dead generation and is dispatched again under a new attempt
  with the same stable request id, so provider accounting reconciles. The checkpoint, the attempt number and the digest
  are :mod:`tracex.engine.state`'s (``load_committed``, ``record_agent_run``, ``commit_outcome``); this module used to
  carry a second copy of that rule, with its own digest, its own attempt count and no ``ended_at`` on a closed row. One
  rule now, and a resumed unit is read the same way a resumed specialist task is.

The unit's ``execute`` callable is the whole seam to the model layer: it receives the review's shared ``ReviewBudget``
and the stable request id and returns the gateway's typed ``GenerationResponse``. This module never sees a connection, a
secret or a prompt, and never raises a provider error upward: typed answers are recorded, a cancel ends the run as
cancelled, and only a fault in our own code propagates, after marking the unit failed with ``internal_error``.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast

from sqlalchemy import Engine

from tracex.agents.models.budget import ReviewBudget
from tracex.agents.models.contracts import (
    GATEWAY_ERROR_MESSAGES,
    OUTAGE_CODES,
    ErrorCode,
    GenerationResponse,
    StaticFallback,
)
from tracex.agents.models.gateway import ModelUsageRecord
from tracex.agents.runtime import TaskOutcome
from tracex.engine.recovery import RunCancelled
from tracex.engine.state import (
    cancel_agent_run,
    commit_outcome,
    fail_agent_run,
    load_committed,
    record_agent_run,
)
from tracex.infrastructure.jobs import leases
from tracex.modules.model_connections.usage import ModelUsageWriter, UsageScope
from tracex.modules.reviews import runs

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


def _classify(response: GenerationResponse) -> tuple[str, str | None, StaticFallback | None]:
    """Terminal activity state, safe reason code and fallback for one typed gateway answer."""
    if response.status == "completed":
        return "completed", None, None
    if response.status == "cancelled":
        return "cancelled", "cancelled", None
    code = response.error.code if response.error is not None else "provider_error"
    fallback = response.fallback if response.error is not None and response.error.code in OUTAGE_CODES else None
    return "failed", code, fallback


def _coverage(state: str, reason: str | None) -> tuple[str, str | None]:
    """The coverage record for a terminal unit: what a customer is told ran, in fixed safe words."""
    if state == "completed":
        return "executed", None
    if reason in GATEWAY_ERROR_MESSAGES:
        message = GATEWAY_ERROR_MESSAGES[cast(ErrorCode, reason)][0]
    else:  # a reason this process did not produce still gets fixed safe words, never itself
        message = GATEWAY_ERROR_MESSAGES["provider_error"][0]
    return ("budget_limited" if reason == "budget_exceeded" else "failed"), message


def run_model_unit(engine: Engine, job: leases.ClaimedJob, scope_id: Any, unit: ModelUnit,
                   budget: ReviewBudget, now: datetime, *, stage_id: str) -> UnitOutcome:
    """Dispatch one model unit, persist its activity and outcome, and never re-dispatch a committed one.

    Returns the recorded outcome for every typed gateway answer. Raises ``RunCancelled`` when the run was cancelled
    (before, during or after the call) and lets any other exception propagate after recording the unit as failed with
    ``internal_error``: a fault in our own code fails the run, it is never dressed up as a model outage.

    ``stage_id`` is the stage row the unit's activity is filed under. The caller names it, so this module does not
    import the stage vocabulary it does not own.
    """
    # One stable request id per (run, unit): a crashed attempt retried under a new lease reuses it, so the gateway's
    # duplicate guard and the model_usage rows reconcile across attempts.
    request_id = uuid.uuid5(uuid.NAMESPACE_OID, f"tracex:review-run:{job.run_id}:unit:{unit.key}")
    checkpoint_id = unit_checkpoint_id(unit.key)
    with engine.begin() as conn:
        leases.require_current(conn, job)
        runs.require_not_cancelled(conn, job.run_id)  # a cancel that landed before the dispatch is not spent on
    committed = load_committed(engine, job, checkpoint_id)
    if committed is not None:
        outcome, _row = committed
        return UnitOutcome(unit.key, outcome.state, outcome.reason, outcome.fallback, resumed=True)
    agent_run_id = record_agent_run(
        engine, job, stage_id, None, None, unit.profile,
        {"call_limit": budget.call_limit, "token_limit": budget.token_limit,
         # what a crash during this attempt's call is presumed to have charged: the per-call average
         "restore_tokens": budget.token_limit // max(1, budget.call_limit)},
        "running", now, unit_id=unit.key,
    )
    # The usage sink is scoped to this attempt's activity row and writes outside the unit's commit transaction: a
    # dispatched call costs even when its outcome never commits, and the durable rows are exactly what a resumed
    # attempt restores the budget from.
    usage_sink = ModelUsageWriter(engine, UsageScope(job.project_id, job.run_id, agent_run_id))
    # The model call runs outside any database transaction (Blueprint 04: do not hold database transactions during
    # model or analyzer calls).
    try:
        response: GenerationResponse = asyncio.run(unit.execute(budget, request_id, usage_sink))
    except asyncio.CancelledError:
        cancel_agent_run(engine, job, agent_run_id, now)
        raise
    except Exception as exc:
        # Our own fault, not a provider outcome: recorded by exception type only, then re-raised so the run fails
        # instead of publishing a partial report that hides a bug (D4's "a bug is not a key").
        log.error("model unit %s failed locally: %s", unit.key, type(exc).__name__)
        fail_agent_run(engine, job, agent_run_id, now)
        raise
    state, reason, fallback = _classify(response)
    if state == "cancelled":
        cancel_agent_run(engine, job, agent_run_id, now)
        raise RunCancelled()
    coverage = _coverage(state, reason)
    outcome = TaskOutcome(state=cast(Any, state), reason=reason, coverage=cast(Any, coverage[0]),
                          model_calls=response.model_calls, charged_tokens=response.charged_tokens, fallback=fallback)
    try:
        # The checkpoint, the row's ending and the coverage record are one transaction: a cancel that landed during
        # the call wins over the outcome, and nothing is committed for a cancelled run.
        commit_outcome(engine, job, checkpoint_id, outcome, budget, now, agent_run_id, coverage=coverage,
                       scope_id=scope_id)
    except RunCancelled:
        cancel_agent_run(engine, job, agent_run_id, now)
        raise
    return UnitOutcome(unit.key, state, reason, fallback, resumed=False)
