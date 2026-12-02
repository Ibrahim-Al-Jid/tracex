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

# Run states a customer sees. Internal preparing/validating/publishing are all "running".
PUBLIC_RUN_STATES = ("queued", "running", "completed", "partial", "failed", "cancelled")
TERMINAL_PUBLIC = ("completed", "partial", "failed", "cancelled")
# Stage states: the persisted vocabulary (schema STAGE_STATES), shown as it is.
STAGE_STATES = ("queued", "running", "completed", "skipped", "failed", "cancelled")

# Fixed R1 source-review stages, in order. The ids are stored in stage_runs.stage_id.
STAGES: tuple[tuple[str, str], ...] = (
    ("ingest", "Prepare source"),
    ("static_analysis", "Static analysis"),
    ("report", "Publish report"),
)
STAGE_IDS = tuple(s for s, _ in STAGES)
STAGE_LABELS = dict(STAGES)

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
    "archive_rejected": "The source archive could not be unpacked safely.",
    "tool_timeout": "The analysis tool did not finish within its time limit.",
    "tool_resource_limit": "The analysis tool stopped at its resource limit.",
    "tool_unavailable": "The analysis tool could not be started.",
    "tool_failed": "The analysis tool reported an error.",
    "internal_error": "Something went wrong on our side. The review was stopped and nothing was published.",
}

# Raw failure statuses and error codes raised by the pipeline, mapped to a public reason code.
_RAW_TO_REASON = {
    "artifact_digest_mismatch": "artifact_digest_mismatch",
    "timeout": "tool_timeout",
    "timed_out": "tool_timeout",
    "memory_limit": "tool_resource_limit",
    "resource_limit": "tool_resource_limit",
    "output_limit": "tool_resource_limit",
    "sandbox_unavailable": "tool_unavailable",
    "runner_protocol_error": "tool_unavailable",
    "missing_output": "tool_failed",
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
    if state in ("skipped", "failed"):
        return reason_message(reason or ("internal_error" if state == "failed" else None))
    return STAGE_STATE_MESSAGES.get(state)


def stage_view(row: Any) -> dict[str, Any]:
    state = row.state if row.state in STAGE_STATES else "failed"
    code = reason_code(row.reason) if state in ("skipped", "failed") else None
    return {
        "stage": row.stage_id,
        "label": STAGE_LABELS.get(row.stage_id, "Review step"),
        "state": state,
        "reason_code": code,
        "message": stage_message(state, code),
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "ended_at": row.ended_at.isoformat() if row.ended_at else None,
    }


def failure_view(stages: list[dict[str, Any]]) -> dict[str, str] | None:
    """The failure of a failed run: the first failed stage's reason, in public words."""
    for s in stages:
        if s["state"] == "failed":
            return {"stage": s["stage"], "code": s["reason_code"] or "internal_error",
                    "message": s["message"] or REASON_MESSAGES["internal_error"]}
    return None
