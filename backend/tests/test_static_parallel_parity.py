"""Bounded parallel execution of the static-analysis tools against the serial baseline (R1.7, F3)."""
from __future__ import annotations

import contextlib
import json
import random
import re
import shutil
import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from tests.conftest import _swap_db, run_attempt
from tests.test_pipeline_e2e import TOOL_ROOT, _setup
from tests.tool_requirements import tool_reason

from tracex.core.settings import Settings
from tracex.deterministic.dispatch.run_all import MAX_PARALLELISM, bounded, run_tools
from tracex.engine.run import process_job

NOW = datetime(2026, 1, 1, tzinfo=UTC)
IDS = ["osv-scanner", "semgrep", "tool-c", "tool-d", "tool-e"]


def _tool(tool_id: str, stop) -> dict[str, str]:
    time.sleep(random.Random(tool_id).uniform(0.001, 0.03))  # noqa: S311  # uneven durations, the same each run
    return {"tool": tool_id, "digest": tool_id[::-1]}


@pytest.mark.parametrize("parallelism", [2, 3, 5, 8])
def test_parallel_results_equal_the_serial_baseline(parallelism):
    serial = run_tools(IDS, _tool, lambda: False, 1)
    for _ in range(5):
        assert run_tools(IDS, _tool, lambda: False, parallelism) == serial


def test_no_more_tools_run_at_once_than_the_bound():
    """The peak is measured, not raced: the first ``bound`` tasks wait until all of them are running.

    Asserting the observed peak without that wait made the case a coin toss on a loaded runner - the third worker can
    start after the first has finished, and the peak reads one lower - while a runner that never reached the bound looked
    the same as one that never exceeded it. Holding the first ``bound`` tasks at a barrier makes reaching the bound a
    fact of the run, so the assertion still fails in both directions: a peak above the bound, and a peak below it, which
    is what a runner that runs fewer tools at once than it was asked to produces.
    """
    for bound in (1, 2, 3):
        lock, state = threading.Lock(), {"now": 0, "peak": 0, "started": 0}
        barrier = threading.Barrier(bound)

        def run_one(tool_id, stop, lock=lock, state=state, barrier=barrier, bound=bound):
            with lock:
                state["now"] += 1
                state["peak"] = max(state["peak"], state["now"])
                index = state["started"]
                state["started"] += 1
            if index < bound:
                # Every task up to the bound is inside the tool at the same time: the bound is reached by construction.
                # A runner that never reaches the bound breaks the barrier on the timeout, and the assertion below fails.
                with contextlib.suppress(threading.BrokenBarrierError):
                    barrier.wait(timeout=30)
            time.sleep(0.02)
            with lock:
                state["now"] -= 1
            return tool_id

        run_tools(IDS, run_one, lambda: False, bound)
        assert state["peak"] == min(bound, len(IDS))


def test_the_bound_is_clamped_to_one_to_eight():
    assert [bounded(v) for v in (-3, 0, 1, 4, 8, 99)] == [1, 1, 1, 4, MAX_PARALLELISM, MAX_PARALLELISM]


def test_the_first_failure_in_tool_order_is_the_one_raised_every_time():
    def run_one(tool_id, stop):
        if tool_id == "tool-c":
            time.sleep(0.03)  # fails last in time, first in order
            raise ValueError("c")
        if tool_id == "tool-e":
            raise KeyError("e")  # fails first in time
        return tool_id

    for _ in range(5):
        with pytest.raises(ValueError, match="c"):
            run_tools(IDS, run_one, lambda: False, 5)


def test_a_failure_tells_the_running_siblings_to_stop_and_they_are_waited_for():
    started, stopped = threading.Event(), threading.Event()

    def run_one(tool_id, stop):
        if tool_id == "semgrep":
            started.wait(2)
            raise RuntimeError("boom")
        started.set()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if stop():
                stopped.set()
                return tool_id
            time.sleep(0.005)
        raise AssertionError("never told to stop")

    with pytest.raises(RuntimeError, match="boom"):
        run_tools(["semgrep", "osv-scanner"], run_one, lambda: False, 2)
    assert stopped.is_set()  # run_tools returned only after the sibling saw the stop


def test_a_cancel_reaches_every_running_tool():
    seen: list[bool] = []
    run_tools(IDS, lambda tool_id, stop: seen.append(stop()), lambda: True, 3)
    assert seen == [True] * len(IDS)


def test_the_setting_defaults_to_the_serial_baseline_and_rejects_nonsense(monkeypatch):
    monkeypatch.delenv("TRACEX_ANALYZER_PARALLELISM", raising=False)
    assert Settings(_env_file=None).analyzer_parallelism == 1  # type: ignore[call-arg]
    for bad in ("0", "9", "-1"):
        monkeypatch.setenv("TRACEX_ANALYZER_PARALLELISM", bad)
        with pytest.raises(ValueError):
            Settings(_env_file=None)  # type: ignore[call-arg]


pytestmark_e2e = pytest.mark.skipif(not (TOOL_ROOT / "bin" / "semgrep").exists() or shutil.which("bwrap") is None,
                                    reason=tool_reason("semgrep", bubblewrap=True))


@pytest.fixture
def second_db_url(pg_admin_url: str):
    """A second empty database, so the parallel run does not see the serial run's rows."""
    name = "tx_" + uuid.uuid4().hex[:12]
    admin = create_engine(pg_admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        yield _swap_db(pg_admin_url, name)
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def _report(url: str, tmp_path: Path, parallelism: int) -> tuple[str, dict]:
    eng, _w, store, job = _setup(url, tmp_path, "positive")
    state = process_job(run_attempt(eng, job, store, parallelism=parallelism))
    with eng.connect() as c:
        rep = json.loads(c.execute(text("SELECT payload_ref FROM reports")).scalar_one()[len("inline:"):])
    eng.dispose()
    return state, rep


_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def _shape(value, seen: dict[str, str]):
    """The report with every random id replaced by its order of first appearance: two runs have different ids by
    design, so what must match is everything else and which ids stand for the same thing."""
    if isinstance(value, dict):
        return {k: _shape(v, seen) for k, v in value.items()}
    if isinstance(value, list):
        return [_shape(v, seen) for v in value]
    if isinstance(value, str) and _UUID.match(value):
        return seen.setdefault(value, f"<id{len(seen)}>")
    return value


@pytestmark_e2e
def test_a_full_review_gives_the_same_report_serial_and_parallel(fresh_db_url, second_db_url, tmp_path):
    serial_state, serial = _report(fresh_db_url, tmp_path / "s", 1)
    parallel_state, parallel = _report(second_db_url, tmp_path / "p", 4)
    assert (serial_state, parallel_state) == ("completed", "completed")
    assert serial["findings"]
    assert _shape(parallel, {}) == _shape(serial, {})
