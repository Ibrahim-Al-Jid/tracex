"""Two states a stop and a lost claim used to leave undefined.

The CI flake behind these tests had two faces. A run whose tool exited 2 was reported as ``failed:tool_failed`` even
though a stop had been asked for. And shard 4 reported ``AttributeError: 'NoneType' object has no attribute 'job_id'``
on 2026-12-04: an attempt had ended before the job was left for reclaim, the second claim answered ``None``, and the
pipeline went on to write with it. Each test names the single change that makes it fail.
"""
from __future__ import annotations

import pytest
from sqlalchemy import text
from tests.test_pipeline_e2e import NOW, TOOL_ROOT, _setup
from tests.test_r15_last_proofs import _both

from tracex.engine import run as pipeline
from tracex.engine.stages import static as static_stage
from tracex.core.limits import load_limits
from tracex.infrastructure.jobs import leases
from tracex.deterministic.dispatch.runner import ToolResult
from tracex.deterministic.dispatch.failure import ToolCancelled, ToolFailure, classify_failure
from tracex.deterministic.catalog import load_registry
from tracex.engine.run import Attempt, _finish_cancelled, process_job

# The shape of the runner's report that the flake produced: exit code 2, about 25 s, a small peak, the memory limit
# it ran under, and no stderr text. The numbers are the CI run's own facts (2026-12-04, backend-tests (1)).
FAILED_OUTCOME = {"status": "failed", "exit_code": 2, "elapsed_ms": 24956, "peak_rss_kb": 12544,
                  "limits": {"memory_bytes": 8589934592}, "stderr_tail": ""}


# --- 1. a stop wins over the exit code the stop may have caused ------------------------------------------------

def test_a_tool_that_a_stop_interrupted_is_cancelled_not_a_failed_tool():
    """Fails if classify_failure builds the failure before it asks about the stop, or never asks: the same stop then
    ends one run cancelled and the next one failed, which is the flake's ``'failed:tool_failed' == 'cancelled'``."""
    assert isinstance(classify_failure(FAILED_OUTCOME, "semgrep", lambda: True), ToolCancelled)


def test_a_tool_that_failed_with_no_stop_is_a_failure_that_names_the_tool_and_its_facts():
    """Fails if the tool id or the numbers are dropped from the failure: the log line then says a run failed and not
    which tool failed or what it measured, which is what made the flake unreadable."""
    exc = classify_failure(FAILED_OUTCOME, "semgrep", lambda: False)
    assert isinstance(exc, ToolFailure)
    assert (exc.status, exc.tool) == ("failed", "semgrep")
    assert exc.facts == {"exit_code": 2, "elapsed_ms": 24956, "peak_rss_kb": 12544, "stderr_class": 0,
                         "memory_limit": 8589934592}
    assert "exit_code=2" in exc.detail


def test_a_successful_tool_run_is_neither_a_failure_nor_a_cancel():
    """A tool that finished its work is a result even when a stop arrived while it ran: the pipeline notices the stop
    before it commits anything, so the run still ends cancelled and the tool's output is not thrown away here."""
    assert classify_failure({"status": "ok", "exit_code": 0}, "semgrep", lambda: True) is None


def test_a_stop_recorded_beside_a_recoverable_tool_failure_remains_cancelled(fresh_db_url, tmp_path, monkeypatch):
    """Cancellation still prevents publication even when a tool independently fails."""
    eng, _w, store, job = _setup(fresh_db_url, tmp_path, "positive")

    def stop_then_fail(*_args, **_kwargs):
        with eng.begin() as c:
            c.execute(text("UPDATE review_runs SET state='cancelled', ended_at=now()"))
        raise ToolFailure("failed", "exit_code=2", {"exit_code": 2}, "semgrep")

    monkeypatch.setattr(static_stage, "run_registered_tool", stop_then_fail)
    assert process_job(Attempt(
                                    engine=eng,
                                    job=job,
                                    store=store,
                                    reg=load_registry(),
                                    limits=load_limits(),
                                    tool_root=TOOL_ROOT,
                                    now=NOW,
                                )) == "cancelled"
    with eng.connect() as c:
        assert c.execute(text("SELECT state FROM review_runs")).scalar_one() == "cancelled"
        assert c.execute(text("SELECT state FROM jobs")).scalar_one() == "cancelled"
        assert c.execute(text("SELECT count(*) FROM reports")).scalar_one() == 0


def test_a_run_stopped_while_its_tool_was_cut_off_ends_cancelled(fresh_db_url, tmp_path, monkeypatch):
    """The other side of the same gate: the exception a stop causes is the stop, so the run and the job end cancelled
    and nothing is reported as a failure."""
    eng, _w, store, job = _setup(fresh_db_url, tmp_path, "positive")

    def stop_then_cancel(*_args, **_kwargs):
        with eng.begin() as c:
            c.execute(text("UPDATE review_runs SET state='cancelled', ended_at=now()"))
        raise ToolCancelled("semgrep")

    monkeypatch.setattr(static_stage, "run_registered_tool", stop_then_cancel)
    assert process_job(Attempt(
                                    engine=eng,
                                    job=job,
                                    store=store,
                                    reg=load_registry(),
                                    limits=load_limits(),
                                    tool_root=TOOL_ROOT,
                                    now=NOW,
                                )) == "cancelled"
    with eng.connect() as c:
        assert c.execute(text("SELECT state FROM review_runs")).scalar_one() == "cancelled"
        assert c.execute(text("SELECT state FROM jobs")).scalar_one() == "cancelled"


def test_the_cancel_path_writes_the_run_row_itself(fresh_db_url, tmp_path):
    """``_finish_cancelled`` writes the run row, and both cancel tests above start from a row a stop had already ended,
    so deleting that UPDATE left them green. This one starts from a run row with no terminal state: ``queued`` with no
    ``ended_at``. It fails if the helper closes the stages and the job but leaves the run row saying queued."""
    eng, _w, _store, job = _setup(fresh_db_url, tmp_path, "positive")
    with eng.connect() as c:
        state, ended = c.execute(text("SELECT state, ended_at FROM review_runs WHERE id=:r"), {"r": job.run_id}).one()
    assert (state, ended) == ("queued", None)  # claimed, nothing written to it yet
    with eng.begin() as c:
        _finish_cancelled(c, job, NOW)
    with eng.connect() as c:
        state, ended = c.execute(text("SELECT state, ended_at FROM review_runs WHERE id=:r"), {"r": job.run_id}).one()
        assert (state, ended is not None) == ("cancelled", True)
        assert c.execute(text("SELECT count(*) FROM stage_runs WHERE state IN ('running','queued')")).scalar_one() == 0
        assert c.execute(text("SELECT state FROM jobs")).scalar_one() == "cancelled"


def test_a_run_with_only_a_failed_tool_publishes_partial_coverage(fresh_db_url, tmp_path, monkeypatch):
    eng, _w, store, job = _setup(fresh_db_url, tmp_path, "positive")

    def fail(*_args, **_kwargs):
        raise ToolFailure("failed", "exit_code=2", {"exit_code": 2}, "semgrep")

    monkeypatch.setattr(static_stage, "run_registered_tool", fail)
    assert process_job(Attempt(
                                    engine=eng,
                                    job=job,
                                    store=store,
                                    reg=load_registry(),
                                    limits=load_limits(),
                                    tool_root=TOOL_ROOT,
                                    now=NOW,
                                )) == "partial"
    with eng.connect() as c:
        assert c.execute(text("SELECT state FROM review_runs")).scalar_one() == "partial"
        assert c.execute(text("SELECT count(*) FROM reports")).scalar_one() == 1


# --- 2. a claim that came back empty is a defined refusal, not an attribute error ------------------------------


def test_a_worker_holding_no_claim_is_refused_with_a_stale_lease(engine):
    """Fails if require_current reads ``job.job_id`` before it checks the job: the caller then gets
    ``AttributeError: 'NoneType' object has no attribute 'job_id'``, which is what shard 4 reported."""
    with engine.begin() as c, pytest.raises(leases.StaleLease, match="no claimed job"):
        leases.require_current(c, None)


def test_process_job_refuses_a_job_that_was_never_claimed(engine):
    """Fails if the pipeline accepts ``None`` and discovers it later, inside a transaction, as an AttributeError."""
    with pytest.raises(leases.StaleLease, match="queue returned none"):
        process_job(Attempt(
                                 engine=engine,
                                 job=None,
                                 store=None,
                                 reg=load_registry(),
                                 limits=load_limits(),
                                 tool_root=TOOL_ROOT,
                                 now=NOW,
                             ))  # type: ignore[arg-type]
    with engine.connect() as c:  # nothing was written by the refusal
        assert c.execute(text("SELECT count(*) FROM jobs")).scalar_one() == 0


def test_the_heartbeat_and_the_finish_of_a_lost_claim_are_refused_the_same_way(engine):
    """Both write through require_current; a caller that lost its claim gets one exception type from either."""
    with engine.begin() as c, pytest.raises(leases.StaleLease):
        leases.heartbeat(c, None, NOW, 60)  # type: ignore[arg-type]
    with engine.begin() as c, pytest.raises(leases.StaleLease):
        leases.finish(c, None, "cancelled")  # type: ignore[arg-type]


def test_a_parallel_tool_failure_keeps_its_sibling_running(fresh_db_url, tmp_path, monkeypatch):
    eng, _w, store, job = _setup(fresh_db_url, tmp_path, _both(tmp_path))

    def one_fails_one_completes(reg, tool_id, *args, **kwargs):
        if tool_id == "semgrep":
            raise ToolFailure("failed", "exit_code=2", {"exit_code": 2}, tool_id)
        assert not kwargs["should_stop"]()
        return ToolResult(tool_id, reg.tools[tool_id]["version"], "ok", 0, 0, 0,
                          scanned_paths=["package-lock.json", "package.json"])

    monkeypatch.setattr(static_stage, "run_registered_tool", one_fails_one_completes)
    result = process_job(Attempt(
                                      engine=eng,
                                      job=job,
                                      store=store,
                                      reg=load_registry(),
                                      limits=load_limits(),
                                      tool_root=TOOL_ROOT,
                                      now=NOW,
                                      parallelism=2,
                                  ))
    assert result == "partial"
    with eng.connect() as c:
        state, ended = c.execute(text("SELECT state, ended_at FROM review_runs")).one()
        assert (state, ended is not None) == ("partial", True)
        assert c.execute(text("SELECT count(*) FROM stage_runs WHERE state IN ('running','queued')")).scalar_one() == 0
        assert c.execute(text("SELECT state FROM jobs")).scalar_one() == "succeeded"
