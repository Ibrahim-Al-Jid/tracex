"""Public run and stage status (A6, TRX-05).

One place decides what a customer is told about a review. The database keeps the internal run states
(``preparing``, ``validating``, ``publishing`` ...) and stage rows; everything the API shows goes through here, so
the scan, the list, the status, the findings page and the report agree on the state and use the same fixed words.

Messages are an allowlist keyed by state or reason code. A reason code that is not in the list becomes
``internal_error`` with the generic message, so an exception name, a path, a tool's stderr or any text a worker
happened to store can never reach a response.
"""

from __future__ import annotations

from typing import Any

from tracex.core.model_contracts import GATEWAY_ERROR_MESSAGES
from tracex.modules.reviews.stages import STAGE_LABELS, STAGE_STATES

# Run states a customer sees. Internal preparing/validating/publishing are all "running".
PUBLIC_RUN_STATES = ("queued", "running", "completed", "partial", "failed", "cancelled")

RUN_MESSAGES = {
    "queued": "Waiting to start.",
    "running": "Reviewing your source.",
    "completed": "The review is complete.",
    "partial": "The review finished, but some checks did not run. See coverage for what was and was not reviewed.",
    "failed": "The review could not be completed.",
    "cancelled": "The review was cancelled.",
}

STAGE_STATE_MESSAGES = {
    "queued": "Waiting.",
    "running": "In progress.",
    "completed": "Done.",
    "cancelled": "Cancelled before it finished.",
}

# Reason codes a stage can carry. Safe to show: they describe what happened, never how it failed internally.
REASON_MESSAGES = {
    "no_applicable_files": "No file in the source uses a supported language, so no check applied.",
    "upstream_failed": "Skipped because an earlier step did not finish.",
    "artifact_digest_mismatch": "The stored source no longer matches the digest it was accepted with, so it was not analysed.",
    "object_store_unavailable": "The object store could not be read, so the source could not be fetched. The stored "
                                "source is not missing and nothing is wrong with it: this run can be retried.",
    "archive_rejected": "The source archive could not be unpacked safely.",
    "tool_timeout": "The analysis tool did not finish within its time limit.",
    "review_wall_seconds_exceeded": "The review used its whole wall-clock limit and was stopped before it finished.",
    "tool_resource_limit": "The analysis tool stopped at its resource limit.",
    "tool_unavailable": "The analysis tool could not be started.",
    "tool_output_limit": "The analysis tool wrote more than one run may produce (10 MiB for a result file, "
                        "256 MiB in the scratch space), so the run stopped instead of reading it in full.",
    "tool_failed": "The analysis tool reported an error.",
    "static_checks_failed": "Some static checks failed. See Coverage in the report for details.",
    "dependency_file_unreadable": "OSV could not parse a selected dependency file. Check its format and try again.",
    "no_dependency_versions": "OSV found no package versions in the selected dependency files.",
    "model_not_configured": "No model was set up for this review, so only the deterministic checks ran.",
    "nothing_to_review": "The checks assigned to this specialist found nothing for it to review.",
    "no_supported_input": "This specialist had no supported input, for example no lockfile, so it did not run.",
    "no_advisory_matches": "The dependency checks matched no known advisory, so there was nothing to interpret.",
    "model_unavailable": "The model could not be reached. The deterministic findings are unchanged.",
    "model_rejected": "The model provider refused the request. The deterministic findings are unchanged.",
    "budget_exhausted": "The model budget for this review ran out before this step finished.",
    "invalid_model_output": "The model's answer did not match the required format and was discarded.",
    "no_unresolved_candidates": "The open findings were decided by policy, and the reviewer is not asked about policy "
                                "decisions, so it was not needed.",
    "reviewer_not_available": "No model was available for the conditional reviewer. The deterministic decisions stand.",
    "source_not_shown": "No source code was shared with the model, so it judged the tool evidence alone.",
    "partial_source_shown": "Only part of the eligible source was shown to the model, because of limits or sharing rules.",
    "partial_review": "The reviewer judged only some of the unresolved findings before it stopped.",
    "cancelled": "The review was cancelled before this step finished.",
    "internal_error": "Something went wrong on our side. The review was stopped and nothing was published.",
    # Two publishes raced for one number. The words stay generic on purpose: the collision is our fault, and a reader
    # of the scan has nothing to act on beyond "nothing was published".
    "ordinal_conflict": "Something went wrong on our side. The review was stopped and nothing was published.",
}

# Raw failure statuses and error codes raised by the pipeline, mapped to a public reason code.
_RAW_TO_REASON = {
    "artifact_digest_mismatch": "artifact_digest_mismatch",
    "timeout": "tool_timeout",
    "timed_out": "tool_timeout",
    "memory_limit": "tool_resource_limit",
    "resource_limit": "tool_resource_limit",
    "output_limit": "tool_resource_limit",
    # The runner's own word for both output bounds. It used to fall through to internal_error, which told a
    # customer something went wrong on our side when the tool had simply written too much.
    "output_too_large": "tool_output_limit",
    "sandbox_unavailable": "tool_unavailable",
    "sandbox_failed": "tool_unavailable",
    "runner_protocol_error": "tool_unavailable",
    "missing_output": "tool_failed",
    "invalid_output": "tool_failed",
    # A tool whose own count and the observations built from it disagree. The tool's report is what is broken, so it is
    # a failed tool run and not an internal error (TX-087).
    "output_accounting_broken": "tool_failed",
    "unsafe_output": "tool_failed",
    "tool_reported_errors": "tool_failed",
    "error": "tool_failed",
    "failed": "tool_failed",
}


def public_run_state(raw: str) -> str:
    """Map any stored run state to the six a customer sees. An unknown value is never passed through."""
    if raw in ("completed", "partial", "failed", "cancelled", "queued"):
        return raw
    if raw in ("preparing", "running", "validating", "publishing"):
        return "running"
    return "failed"


def reason_code(raw: str | None) -> str:
    """Public reason code for a stored or raised reason. Anything unrecognised is ``internal_error``."""
    if raw in REASON_MESSAGES:
        return str(raw)
    return _RAW_TO_REASON.get(raw or "", "internal_error")


def reason_message(code: str | None) -> str | None:
    return None if code is None else REASON_MESSAGES[reason_code(code)]


def run_message(state: str) -> str:
    return RUN_MESSAGES[public_run_state(state)]


def stage_message(state: str, reason: str | None) -> str | None:
    if state in ("skipped", "failed") or reason == "static_checks_failed":
        return reason_message(reason or ("internal_error" if state == "failed" else None))
    return STAGE_STATE_MESSAGES.get(state)


def stage_view(row: Any) -> dict[str, Any]:
    state = row.state if row.state in STAGE_STATES else "failed"
    code = reason_code(row.reason) if state in ("skipped", "failed") or row.reason == "static_checks_failed" else None
    return {
        "stage": row.stage_id,
        "label": STAGE_LABELS.get(row.stage_id, "Review step"),
        "state": state,
        "reason_code": code,
        "message": stage_message(state, code),
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "ended_at": row.ended_at.isoformat() if row.ended_at else None,
    }


# Safe words for the reason codes a model unit can record: the gateway's fixed message table (D4/D6),
# so a provider's own text can no more reach the activity projection than it can reach a report.
MODEL_REASON_MESSAGES: dict[str, str] = {code: entry[0] for code, entry in GATEWAY_ERROR_MESSAGES.items()}


# One task that stopped on a fault of ours. Deliberately not REASON_MESSAGES["internal_error"], which says the review was
# stopped and nothing was published: that is true of a failed review and untrue of one failed task in a review that
# carries on, and this message is only ever attached to one task's row.
TASK_INTERNAL_MESSAGE = "This task couldn't complete because of an internal error."


def unit_message(state: str, code: str | None) -> str | None:
    """The allowlisted message for one model unit's activity state and safe reason code."""
    if state == "failed":
        if code in MODEL_REASON_MESSAGES:
            return MODEL_REASON_MESSAGES[code]
        if code == "internal_error":
            return TASK_INTERNAL_MESSAGE
        return REASON_MESSAGES["internal_error"]
    if state == "cancelled":
        return STAGE_STATE_MESSAGES["cancelled"]
    return STAGE_STATE_MESSAGES.get(state)


OPEN_STATES = ("queued", "running")


def settled(state: str, ended_at: Any, cancelled_at: Any) -> tuple[str, Any]:
    """The state a row reads as, and when it ended, for a run that has already stopped.

    A cancelled run cannot leave a row running: the engine's next write for that unit is the one that would have said
    so, and there is no next write once the run is cancelled, so the row would stay ``running`` for good. The run's own
    cancel is the proof, so the projection reads an open row as cancelled at the moment the run ended, and the row on
    disk stays exactly as the engine wrote it: the API adds no writer for ``agent_runs``.
    """
    if cancelled_at is not None and state in OPEN_STATES:
        return "cancelled", cancelled_at
    return state, ended_at


def unit_view(unit_id: str, rows: list[Any], cancelled_at: Any = None) -> dict[str, Any]:
    """One model unit's persisted activity (TRX-05): its latest attempt's state, in fixed words.

    ``rows`` are the unit's ``agent_runs`` attempts oldest-first; the unit shows the newest attempt,
    because that is the attempt the review's outcome rests on, and the attempt count stays visible so a
    retried unit is not mistaken for a first pass. ``cancelled_at`` is the run's own end, when it ended cancelled.
    """
    latest = rows[-1]
    state = latest.state if latest.state in STAGE_STATES else "failed"
    state, ended = settled(state, latest.updated_at, cancelled_at)
    code = latest.reason if state == "failed" else None
    terminal = state in ("completed", "skipped", "failed", "cancelled")
    return {
        "unit": unit_id,
        "label": latest.profile_version,
        "state": state,
        "reason_code": code,
        "message": unit_message(state, code),
        "attempts": len(rows),
        "started_at": rows[0].created_at.isoformat() if rows[0].created_at else None,
        "ended_at": ended.isoformat() if terminal and ended else None,
    }


def failure_view(stages: list[dict[str, Any]]) -> dict[str, str] | None:
    """The failure of a failed run: the first failed stage's reason, in public words."""
    for s in stages:
        if s["state"] == "failed":
            return {"stage": s["stage"], "code": s["reason_code"] or "internal_error",
                    "message": s["message"] or REASON_MESSAGES["internal_error"]}
    return None


AGENT_NAMES = {"AGT-001": "Source and configuration specialist", "AGT-002": "Dependency specialist",
               "AGT-003": "Validation reviewer", "AGT-004": "Policy reviewer"}


def agent_view(row: Any, cancelled_at: Any = None) -> dict[str, Any]:
    """One specialist or reviewer run, in public words. Reasons go through the same allowlist as stages.

    ``cancelled_at`` is the run's own end when it ended cancelled, so a unit the cancel interrupted reads as cancelled
    instead of running forever (see :func:`settled`).
    """
    state = row.state if row.state in STAGE_STATES else "failed"
    state, ended = settled(state, row.ended_at, cancelled_at)
    code = reason_code(row.reason) if state in ("skipped", "failed") or row.reason else None
    # A failed task whose reason is internal_error says what happened to the task, not what happens to a review that
    # stopped: the review-level sentence would be untrue here for exactly the reason the task row exists. The sentence
    # has one home, the constant above, and nothing else in this function or this module moves.
    message = (TASK_INTERNAL_MESSAGE if state == "failed" and code == "internal_error"
               else reason_message(code) if code else STAGE_STATE_MESSAGES.get(state))
    return {
        "agent_id": row.agent_id, "name": AGENT_NAMES.get(row.agent_id, "Review agent"), "state": state,
        "reason_code": code, "message": message,
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "ended_at": ended.isoformat() if ended else None,
        "model_calls": int((row.usage or {}).get("model_calls", 0)), "tokens": int((row.usage or {}).get("charged_tokens", 0)),
    }
