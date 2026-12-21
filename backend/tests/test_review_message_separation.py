"""The task-level sentence cannot be selected by the whole-review path.

The status.py change behind this test is a named single-file exception, and the risk it carries is that a string written
for one failed task leaks into a failed review. These assertions pin the separation rather than describing it: the
whole-review sentence is byte-identical to what it was, every other message in the module is unchanged, and the task
sentence is reachable from exactly one case.
"""
from __future__ import annotations

from types import SimpleNamespace

from tracex.core.model_contracts import GATEWAY_ERROR_MESSAGES
from tracex.modules.reviews import status as pub

REVIEW_SENTENCE = "Something went wrong on our side. The review was stopped and nothing was published."
TASK_SENTENCE = "This task couldn't complete because of an internal error."


def test_the_whole_review_sentence_is_byte_identical() -> None:
    assert pub.REASON_MESSAGES["internal_error"] == REVIEW_SENTENCE
    assert pub.reason_message("internal_error") == REVIEW_SENTENCE
    assert pub.stage_message("failed", "internal_error") == REVIEW_SENTENCE
    assert pub.stage_message("failed", None) == REVIEW_SENTENCE  # a failed stage with no reason still says this
    failed_stage = [{"stage": "validation", "state": "failed", "reason_code": "internal_error",
                     "message": REVIEW_SENTENCE}]
    assert pub.failure_view(failed_stage) == {"stage": "validation", "code": "internal_error",
                                             "message": REVIEW_SENTENCE}


def test_every_other_message_in_the_module_is_unchanged() -> None:
    assert pub.RUN_MESSAGES == {
        "queued": "Waiting to start.",
        "running": "Reviewing your source.",
        "completed": "The review is complete.",
        "partial": "The review finished, but some checks did not run. See coverage for what was and was not reviewed.",
        "failed": "The review could not be completed.",
        "cancelled": "The review was cancelled.",
    }
    assert pub.STAGE_STATE_MESSAGES == {
        "queued": "Waiting.",
        "running": "In progress.",
        "completed": "Done.",
        "cancelled": "Cancelled before it finished.",
    }
    assert pub.run_message("failed") == "The review could not be completed."
    assert pub.stage_message("skipped", "upstream_failed") == pub.REASON_MESSAGES["upstream_failed"]
    for code, (text, _retry) in GATEWAY_ERROR_MESSAGES.items():
        assert pub.MODEL_REASON_MESSAGES[code] == text
    for code, text in pub.REASON_MESSAGES.items():
        assert pub.reason_message(code) == text


def test_the_task_sentence_is_reachable_from_one_case_only() -> None:
    assert pub.unit_message("failed", "internal_error") == TASK_SENTENCE
    # A failed row with no reason at all is untouched by the exception and still says what it said before.
    assert pub.unit_message("failed", None) == REVIEW_SENTENCE
    # Every other failed task row keeps the words it had before the change.
    assert pub.unit_message("failed", "model_unavailable") == REVIEW_SENTENCE
    assert pub.unit_message("failed", "something_nobody_mapped") == REVIEW_SENTENCE
    for state in ("completed", "skipped", "running", "queued"):
        assert pub.unit_message(state, "internal_error") == pub.STAGE_STATE_MESSAGES.get(state)
    assert pub.unit_message("cancelled", "internal_error") == pub.STAGE_STATE_MESSAGES["cancelled"]
    # And nothing outside the task row can produce it.
    assert pub.reason_message("internal_error") != TASK_SENTENCE
    assert pub.stage_message("failed", "internal_error") != TASK_SENTENCE
    assert pub.run_message("failed") != TASK_SENTENCE


def test_a_unit_row_that_names_an_allowlisted_gateway_reason_gets_that_code_s_message() -> None:
    """The helper's own contract: a failed unit with an allowlisted gateway reason returns that code's fixed message.

    This pins the input and output of a pure function, not a persisted path. No writer in the engine stores a gateway
    code as a unit reason, so this states what the helper does with an input its own table names as one it can map, and
    it does not claim that a row can carry one. The assertions are exact so that a task-outcome sentence, or a
    provider's own text in place of the mapped message, would fail them.
    """
    assert pub.unit_message("failed", "rate_limited") == "The provider is limiting requests. Try again later."
    assert pub.unit_message("failed", "rate_limited") == GATEWAY_ERROR_MESSAGES["rate_limited"][0]
    assert pub.unit_message("failed", "rate_limited") not in (REVIEW_SENTENCE, TASK_SENTENCE)


def test_a_failed_review_row_still_cannot_carry_the_task_sentence() -> None:
    row = SimpleNamespace(stage_id="validation", state="failed", reason="internal_error", started_at=None, ended_at=None)
    view = pub.stage_view(row)
    assert view["message"] == REVIEW_SENTENCE
    run_view = SimpleNamespace(state="failed", reason="internal_error", report_available=False)
    assert pub.public_run_state(run_view.state) == "failed"
    assert pub.run_message(run_view.state) == "The review could not be completed."
