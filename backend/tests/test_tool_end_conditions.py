"""A timeout and a runner error are two conditions, and they read as two (ERR-10).

A tool can end for a reason that is not the tool failing: it outlives its wall clock, or the runner refuses the request
before any tool starts. Both used to surface badly. The dispatcher's own deadline raised a subprocess exception that
nothing caught, and the runner's refusal carried the status ``rejected``, which no reason table knew, so both were
reported as an internal error - "something went wrong on our side" - when the run had done exactly what it was told.

These tests pin the classification, the dispatcher's deadline, and the public words a reader ends up with.
"""

from __future__ import annotations

import subprocess
import time

import pytest

from tracex.deterministic.dispatch import runner as dispatch
from tracex.deterministic.dispatch.failure import ToolFailure, classify_failure
from tracex.modules.reviews import status


def test_the_runners_own_timeout_is_a_timeout() -> None:
    failed = classify_failure({"status": "timeout", "exit_code": -9}, "semgrep")
    assert isinstance(failed, ToolFailure) and failed.status == "timeout"
    assert status.reason_code(failed.status) == "tool_timeout"


def test_a_refused_request_is_the_tool_being_unavailable_not_our_error() -> None:
    failed = classify_failure({"status": "rejected", "error": "RunnerError: unknown profile"}, "semgrep")
    assert isinstance(failed, ToolFailure)
    assert failed.status == "sandbox_failed", "the runner refused the request; no tool ran and none failed"
    assert status.reason_code(failed.status) == "tool_unavailable"
    assert status.reason_code(failed.status) != "internal_error"


def test_the_dispatchers_deadline_is_the_same_condition_as_the_runners(monkeypatch) -> None:
    """The client-side stop reports the same status the runner's own timer reports, with the bound it applied."""
    class _Stuck:
        args = ["bwrap"]
        pid = 1

        def communicate(self, timeout=None):  # noqa: ANN001, ANN201 - the first wait is what is being driven
            if timeout is not None:
                raise subprocess.TimeoutExpired(self.args, timeout)
            return "", ""

        def wait(self, timeout=None):  # noqa: ANN001, ANN201
            return 0

    monkeypatch.setattr(dispatch, "_stop", lambda proc: None)
    with pytest.raises(ToolFailure) as caught:
        dispatch.poll_or_timeout(_Stuck(), None, "semgrep", time.monotonic() - 1, 90)
    assert caught.value.status == "timeout"
    assert caught.value.facts == {"wall_seconds": 90}
    assert status.reason_code(caught.value.status) == "tool_timeout"


def test_a_cancel_is_still_a_cancel_and_not_a_timeout(monkeypatch) -> None:
    class _Running:
        args = ["bwrap"]
        pid = 1

        def communicate(self, timeout=None):  # noqa: ANN001, ANN201
            if timeout is not None:
                raise subprocess.TimeoutExpired(self.args, timeout)
            return "", ""

        def wait(self, timeout=None):  # noqa: ANN001, ANN201
            return 0

    monkeypatch.setattr(dispatch, "_stop", lambda proc: None)
    with pytest.raises(dispatch.ToolCancelled):
        dispatch.poll_or_timeout(_Running(), lambda: True, "semgrep", time.monotonic() + 60, 90)
