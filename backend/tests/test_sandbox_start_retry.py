"""Z2, Ibrahim's decision of 5 December 2026: a failed sandbox start is retried once, then fails the review.

Tool failure stays fail-closed (SEC-010): a review never reports coverage it does not have. The one bounded retry is for
the start of the sandbox, not for a tool that ran and failed, and a second failed start is `sandbox_unavailable`, which
the status route maps to `tool_unavailable`.

No bubblewrap and no real tool here: the start itself is what is under test, so subprocess.Popen is replaced.
"""
from __future__ import annotations

import errno
from pathlib import Path
from typing import Any

import pytest

from tracex.core.limits import load_limits, repo_root
from tracex.intelligence.tools import dispatcher
from tracex.intelligence.tools.dispatcher import ToolFailure
from tracex.intelligence.tools.registry import load_registry

RUNNER = repo_root() / "analyzer-runtime" / "runner" / "runner.py"


class FakeProcess:
    """Stands in for a started runner: only what the retry returns is checked here."""

    def __init__(self) -> None:
        self.returncode = 0


def test_a_transient_start_failure_is_retried_once_and_returns_the_second_process(monkeypatch):
    calls: list[int] = []

    def fake_popen(*_a: Any, **_k: Any) -> FakeProcess:
        calls.append(1)
        if len(calls) == 1:
            raise OSError(errno.EAGAIN, "Resource temporarily unavailable")
        return FakeProcess()

    monkeypatch.setattr(dispatcher.subprocess, "Popen", fake_popen)
    proc = dispatcher._start_runner(RUNNER, "/tmp/request.json")
    assert isinstance(proc, FakeProcess)
    assert len(calls) == 2  # exactly one retry


def test_a_second_start_failure_is_sandbox_unavailable_with_its_numbers(monkeypatch):
    calls: list[int] = []

    def always_fails(*_a: Any, **_k: Any) -> Any:
        calls.append(1)
        raise OSError(errno.EAGAIN, "Resource temporarily unavailable")

    monkeypatch.setattr(dispatcher.subprocess, "Popen", always_fails)
    with pytest.raises(ToolFailure) as caught:
        dispatcher._start_runner(RUNNER, "/tmp/request.json")
    assert caught.value.status == "sandbox_unavailable"
    assert caught.value.facts == {"attempts": 2, "errno": errno.EAGAIN}
    assert len(calls) == 2  # bounded: never a third attempt


def test_the_retry_reaches_the_registered_tool_entry_point(monkeypatch, tmp_path):
    """The public entry point carries the retry: two failed starts, one failure, and nothing published."""
    calls: list[int] = []

    def always_fails(*_a: Any, **_k: Any) -> Any:
        calls.append(1)
        raise OSError(errno.ENOMEM, "Cannot allocate memory")

    monkeypatch.setattr(dispatcher.subprocess, "Popen", always_fails)
    reg = load_registry()
    with pytest.raises(ToolFailure) as caught:
        dispatcher.run_registered_tool(reg, "semgrep", tmp_path, "configuration", Path("/tmp/sg"), load_limits(),
                                       targets=["app.py"])
    assert caught.value.status == "sandbox_unavailable"
    assert caught.value.tool == "" or caught.value.tool == "semgrep"
    assert len(calls) == 2


def test_a_tool_that_started_and_failed_is_not_retried(monkeypatch, tmp_path):
    """The retry is for the start only: a runner that starts and reports a failure is not started again."""
    calls: list[int] = []

    class FailingRunner:
        def __init__(self) -> None:
            self.returncode = 2

        def poll(self) -> int:
            return 2

        def communicate(self, timeout: float | None = None) -> tuple[str, str]:
            return '{"exit_code": 2, "tool_version": "x", "elapsed_ms": 1, "cpu_ms": 1, "output_bytes": 0}', "boom"

    def starts_once(*_a: Any, **_k: Any) -> FailingRunner:
        calls.append(1)
        return FailingRunner()

    monkeypatch.setattr(dispatcher.subprocess, "Popen", starts_once)
    reg = load_registry()
    with pytest.raises(ToolFailure):
        dispatcher.run_registered_tool(reg, "semgrep", tmp_path, "configuration", Path("/tmp/sg"), load_limits(),
                                       targets=["app.py"])
    assert len(calls) == 1  # started once, failed once, never restarted
