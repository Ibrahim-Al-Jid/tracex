"""A cancelled run stops the tool it is running, instead of waiting out the tool's wall clock.

The pipeline used to check for a cancel only between stages, so a cancel during static analysis was noticed after the
tool had finished: the sandbox, the CPU and the memory stayed busy for a run nobody would read, and the customer waited
for a result that would then be thrown away. The tool now runs in its own process group and is polled, and a cancel
stops it.
"""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from tests.test_api_flow import zip_bytes
from tests.test_status_contract import _scan, _status, _work, env  # noqa: F401  the API world these tests drive

from tracex.core.limits import load_limits
from tracex.deterministic.dispatch import failure
from tracex.deterministic.dispatch import runner as execution
from tracex.engine.run import STOP_CHECK_SECONDS
from tracex.engine.stages import static as static_stage

SLEEPING_RUNNER = "import time\ntime.sleep(60)\n"
ANSWER_RUNNER = """
import json, pathlib, sys
req = json.loads(pathlib.Path(sys.argv[sys.argv.index("--request") + 1]).read_text())
out = pathlib.Path(req["output_dir"])
(out / "out.json").write_text(json.dumps({"results": [], "paths": {"scanned": []}}))
print(json.dumps({"status": "ok", "tool_version": "1.0", "elapsed_ms": 1, "cpu_ms": 1, "output_bytes": 2}))
"""


def _repo_with_runner(tmp_path: Path, source: str) -> Path:
    runner = tmp_path / "sandbox" / "runner"
    runner.mkdir(parents=True)
    (runner / "runner.py").write_text(source)
    return tmp_path


def _registry() -> SimpleNamespace:
    return SimpleNamespace(tools={"semgrep": {"profile": "semgrep-json", "rule_pack": "configuration",
                                              "output_file": "out.json"}})


def test_a_cancel_stops_the_running_tool(tmp_path: Path) -> None:
    repo = _repo_with_runner(tmp_path, SLEEPING_RUNNER)
    started = time.monotonic()
    with pytest.raises(failure.ToolCancelled):
        execution.run_registered_tool(_registry(), "semgrep", tmp_path, tmp_path, load_limits(), repo=repo,
                            targets=["a.js"], stop_requested=lambda: time.monotonic() - started > 1.0)
    elapsed = time.monotonic() - started
    assert elapsed < 20, f"the tool was not stopped: {elapsed:.1f}s after a cancel at 1s"


def test_a_tool_that_finishes_still_answers_its_outcome(tmp_path: Path) -> None:
    """The polling loop must not change what a normal run returns."""
    repo = _repo_with_runner(tmp_path, ANSWER_RUNNER)
    result = execution.run_registered_tool(_registry(), "semgrep", tmp_path, tmp_path, load_limits(),
                                 repo=repo, targets=["a.js"], stop_requested=lambda: False)
    assert (result.status, result.tool_version, result.observations) == ("ok", "1.0", [])


def test_a_cancel_while_the_tool_runs_ends_the_run_as_cancelled(env, monkeypatch) -> None:  # noqa: F811
    eng, store, client, headers, pid, sid = _scan(env, zip_bytes({"a.js": b"x=1"}), "key-cancel-mid-tool")
    job, run = _work(eng, store)

    def fake_tool(*args, **kwargs):
        assert kwargs["stop_requested"]() is False  # the run is still running when the tool starts
        with eng.begin() as c:
            c.execute(text("UPDATE review_runs SET state='cancelled', ended_at=now() WHERE id=:r"), {"r": job.run_id})
        # The answer is a memory read of the stop signal, which whoever watches the run fills on its own cadence: the
        # lease heartbeat for the worker, STOP_CHECK_SECONDS for a caller that passes no signal. So the stop is seen
        # within one tick, not at once, and that bound is what this waits out (core/stop.py states it).
        deadline = time.monotonic() + STOP_CHECK_SECONDS + 2.0
        while time.monotonic() < deadline and kwargs["stop_requested"]() is not True:
            time.sleep(0.02)
        assert kwargs["stop_requested"]() is True  # the same question the dispatcher asks, answered within one tick
        raise failure.ToolCancelled()

    monkeypatch.setattr(static_stage, "run_registered_tool", fake_tool)
    assert run() == "cancelled"
    st = _status(client, pid, sid)
    states = {s["stage"]: s["state"] for s in st["stages"]}
    assert st["state"] == "cancelled"
    # Ingest had already finished; the tool that was running is cancelled and so is everything after it, with nothing
    # left queued or running.
    assert (states["ingest"], states["static_analysis"], states["report"]) == ("completed", "cancelled", "cancelled")


class _FakeProc:
    """A process whose first wait times out and whose next one answers, so the poll loop can be driven without a sandbox."""

    pid = 0
    args = ["runner"]

    def __init__(self, first: BaseException) -> None:
        self.first = first

    def communicate(self, timeout=None):  # noqa: ANN001, ANN201
        if self.first is not None:
            exc, self.first = self.first, None
            raise exc
        return "", ""

    def wait(self, timeout=None):  # noqa: ANN001, ANN201
        return 0


def test_a_stop_check_that_fails_is_not_a_stop_and_the_tool_is_still_stopped(monkeypatch) -> None:
    """Fails if stop_requested() is called without a try: the pipeline's check is a database read, so a transient error
    used to leave this loop as an exception with the sandbox still running to its own wall limit."""
    stops: list[object] = []
    monkeypatch.setattr(execution, "_stop", lambda proc: stops.append(proc))

    def stop_requested():
        raise RuntimeError("the database answered badly")

    proc = _FakeProc(subprocess.TimeoutExpired("runner", 1))
    with pytest.raises(subprocess.TimeoutExpired):  # the deadline decides, not the failed check
        execution._poll_process(proc, stop_requested, "semgrep", time.monotonic() - 1, 150)
    assert proc in stops, "the sandbox was left running"


def test_a_wait_that_fails_stops_the_sandbox_before_the_exception_goes_on(monkeypatch) -> None:
    stops: list[object] = []
    monkeypatch.setattr(execution, "_stop", lambda proc: stops.append(proc))
    proc = _FakeProc(OSError("the pipe broke"))
    with pytest.raises(OSError, match="the pipe broke"):
        execution._poll_process(proc, lambda: False, "semgrep", time.monotonic() + 60, 150)
    assert proc in stops, "an exception left the sandbox running"


def test_a_cancel_leaves_no_orphan_process_behind(tmp_path: Path) -> None:
    """P1-007: the runner is not the only process. Inside the sandbox it starts the tool, and the tool may start its own
    children, so a cancel that stopped only the runner would leave the work running with nobody reading it. The runner
    is the head of its own process group, and both it and what it started have to be gone when the cancel returns."""
    pids = tmp_path / "pids.txt"
    runner = f"""
import os, subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
open({str(pids)!r}, "w").write(f"{{os.getpid()}} {{child.pid}}")
time.sleep(60)
"""
    repo = _repo_with_runner(tmp_path, runner)
    started = time.monotonic()
    with pytest.raises(failure.ToolCancelled):
        execution.run_registered_tool(_registry(), "semgrep", tmp_path, tmp_path, load_limits(),
                                       repo=repo, targets=["a.js"],
                                       stop_requested=lambda: time.monotonic() - started > 1.0)
    parent, child = (int(p) for p in pids.read_text().split())
    # SIGTERM goes to the group, so both are expected to be gone when the cancel returns. A pid that has exited but
    # whose parent died first stays a zombie until the container's PID 1 reaps it, and a zombie holds no CPU, memory or
    # sandbox: it is not an orphan process. Anything still in a running state is.
    gone_by = time.monotonic() + 10
    while time.monotonic() < gone_by:
        alive = [pid for pid in (parent, child) if _still_running(pid)]
        if not alive:
            return
        time.sleep(0.05)
    pytest.fail(f"still running after the cancel: {alive}")


def _still_running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except (OSError, IndexError):
        return False
    return state != "Z"
