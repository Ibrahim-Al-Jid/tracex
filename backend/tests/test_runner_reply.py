"""A runner reply the dispatcher cannot read is a protocol failure, not our internal error (ERR-28).

The runner writes one JSON object. Anything else - an empty line, a truncated object, a list, or an object missing the
fields a successful run must carry - means the two sides disagree about the protocol. That is a failed tool run with a
code of its own. It used to escape as a KeyError on the first field the dispatcher read, nothing caught it, and the run
was reported as ``internal_error``: the customer was told something went wrong on our side when the reply was the thing
that was wrong.
"""

from __future__ import annotations

import json

import pytest

from tracex.deterministic.dispatch.failure import ToolFailure
from tracex.deterministic.dispatch.runner import runner_reply
from tracex.modules.reviews import status

OK = {"status": "ok", "tool_version": "1.2.3", "elapsed_ms": 12, "cpu_ms": 3, "output_bytes": 40}


def test_a_complete_reply_is_returned_as_it_arrived() -> None:
    assert runner_reply(json.dumps(OK) + "\n", "semgrep") == OK


@pytest.mark.parametrize("stdout", [
    "",
    "\n\n",
    '{"status": "ok", "tool_version": "1.2.3", "elapsed_ms": 12',   # truncated mid-object
    "[1, 2, 3]",                                                      # valid JSON, not an object
    '{"tool_version": "1.2.3"}',                                      # no status at all
    json.dumps({"status": "ok", "tool_version": "1.2.3", "elapsed_ms": 12, "cpu_ms": 3}),  # no output_bytes
    json.dumps({"status": "ok", "tool_version": None, "elapsed_ms": 12, "cpu_ms": 3, "output_bytes": 40}),
    json.dumps({"status": "ok", "tool_version": "1", "elapsed_ms": "12", "cpu_ms": 3, "output_bytes": 40}),
])
def test_an_incomplete_reply_is_a_protocol_failure(stdout: str) -> None:
    with pytest.raises(ToolFailure) as caught:
        runner_reply(stdout, "semgrep")
    assert caught.value.status == "runner_protocol_error"
    assert caught.value.tool == "semgrep"


def test_a_protocol_failure_is_not_reported_as_an_internal_error() -> None:
    """What the customer is told: the tool could not be run, not that the review broke on our side."""
    assert status.reason_code("runner_protocol_error") == "tool_unavailable"
    assert status.reason_message("runner_protocol_error") != status.reason_message("internal_error")


def test_a_failed_status_without_the_ok_fields_is_still_the_runner_s_answer() -> None:
    """A failure reply carries its own status and its numbers are optional; only a successful one must be complete."""
    reply = {"status": "timeout", "exit_code": -9}
    assert runner_reply(json.dumps(reply), "semgrep") == reply
