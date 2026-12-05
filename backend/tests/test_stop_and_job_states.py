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

from tracex.core.limits import load_limits
from tracex.infrastructure.jobs import leases
from tracex.intelligence.tools.dispatcher import ToolCancelled, ToolFailure, classify_failure
from tracex.intelligence.tools.registry import load_registry
from tracex.modules.reviews import pipeline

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


def test_a_run_where_a_stop_was_recorded_and_a_tool_really_failed_fails(fresh_db_url, tmp_path, monkeypatch):
    """A stop recorded beside a genuine failure must not hide the failure. The exception here is a ``ToolFailure``, not
    the stop, so the attempt is a verdict on the review and the job ends failed. Fails if the cancel branch is taken on
    any exception once a stop is recorded, which is how a crashed tool came out as a cancelled run."""
    eng, _w, store, job = _setup(fresh_db_url, tmp_path, "positive")

    def stop_then_fail(*_args, **_kwargs):
        with eng.begin() as c:
            c.execute(text("UPDATE review_runs SET state='cancelled', ended_at=now()"))
        raise ToolFailure("failed", "exit_code=2", {"exit_code": 2}, "semgrep")

    monkeypatch.setattr(pipeline, "run_registered_tool", stop_then_fail)
    assert pipeline.process_job(eng, job, store, load_registry(), load_limits(), TOOL_ROOT, NOW) == "failed:tool_failed"
    with eng.connect() as c:
        # The owner's stop already ended the run row, and nothing here overwrites a terminal row: it keeps the verdict
        # the owner asked for, while the job records that this attempt failed.
        assert c.execute(text("SELECT state FROM review_runs")).scalar_one() == "cancelled"
        assert c.execute(text("SELECT state FROM jobs")).scalar_one() == "failed"


def test_a_run_stopped_while_its_tool_was_cut_off_ends_cancelled(fresh_db_url, tmp_path, monkeypatch):
    """The other side of the same gate: the exception a stop causes is the stop, so the run and the job end cancelled
    and nothing is reported as a failure."""
    eng, _w, store, job = _setup(fresh_db_url, tmp_path, "positive")

    def stop_then_cancel(*_args, **_kwargs):
        with eng.begin() as c:
            c.execute(text("UPDATE review_runs SET state='cancelled', ended_at=now()"))
        raise ToolCancelled("semgrep")

    monkeypatch.setattr(pipeline, "run_registered_tool", stop_then_cancel)
    assert pipeline.process_job(eng, job, store, load_registry(), load_limits(), TOOL_ROOT, NOW) == "cancelled"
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
        pipeline._finish_cancelled(c, job, NOW)
    with eng.connect() as c:
        state, ended = c.execute(text("SELECT state, ended_at FROM review_runs WHERE id=:r"), {"r": job.run_id}).one()
        assert (state, ended is not None) == ("cancelled", True)
        assert c.execute(text("SELECT count(*) FROM stage_runs WHERE state IN ('running','queued')")).scalar_one() == 0
        assert c.execute(text("SELECT state FROM jobs")).scalar_one() == "cancelled"


def test_a_run_whose_tool_failed_with_no_stop_still_fails(fresh_db_url, tmp_path, monkeypatch):
    """The other half: without a stop the same failure must still fail the run. Fails if the cancel check is written
    so broadly that every tool failure reads as cancelled."""
    eng, _w, store, job = _setup(fresh_db_url, tmp_path, "positive")

    def fail(*_args, **_kwargs):
        raise ToolFailure("failed", "exit_code=2", {"exit_code": 2}, "semgrep")

    monkeypatch.setattr(pipeline, "run_registered_tool", fail)
    assert pipeline.process_job(eng, job, store, load_registry(), load_limits(), TOOL_ROOT, NOW) == "failed:tool_failed"
    with eng.connect() as c:
        assert c.execute(text("SELECT state FROM review_runs")).scalar_one() == "failed"


# --- 2. a claim that came back empty is a defined refusal, not an attribute error ------------------------------


def test_a_worker_holding_no_claim_is_refused_with_a_stale_lease(engine):
    """Fails if require_current reads ``job.job_id`` before it checks the job: the caller then gets
    ``AttributeError: 'NoneType' object has no attribute 'job_id'``, which is what shard 4 reported."""
    with engine.begin() as c, pytest.raises(leases.StaleLease, match="no claimed job"):
        leases.require_current(c, None)


def test_process_job_refuses_a_job_that_was_never_claimed(engine):
    """Fails if the pipeline accepts ``None`` and discovers it later, inside a transaction, as an AttributeError."""
    with pytest.raises(leases.StaleLease, match="queue returned none"):
        pipeline.process_job(engine, None, None, load_registry(), load_limits(), TOOL_ROOT, NOW)  # type: ignore[arg-type]
    with engine.connect() as c:  # nothing was written by the refusal
        assert c.execute(text("SELECT count(*) FROM jobs")).scalar_one() == 0


def test_the_heartbeat_and_the_finish_of_a_lost_claim_are_refused_the_same_way(engine):
    """Both write through require_current; a caller that lost its claim gets one exception type from either."""
    with engine.begin() as c, pytest.raises(leases.StaleLease):
        leases.heartbeat(c, None, NOW, 60)  # type: ignore[arg-type]
    with engine.begin() as c, pytest.raises(leases.StaleLease):
        leases.finish(c, None, "cancelled")  # type: ignore[arg-type]


def test_a_parallel_run_where_one_tool_failed_and_a_sibling_was_stopped_fails(fresh_db_url, tmp_path, monkeypatch):
    """Fails on both halves of the audit's finding. The sibling's cancel used to win in tool order, so a genuine failure
    was reported as a cancelled run; and the cancelled handler closed the stages and the job but never wrote the run
    row, so the run stayed running with no report and the failure was recorded nowhere."""
    eng, _w, store, job = _setup(fresh_db_url, tmp_path, _both(tmp_path))

    def one_fails_one_is_stopped(reg, tool_id, *args, **kwargs):
        if tool_id == "osv-scanner":  # first in tool order: the cancel the failing sibling caused
            raise ToolCancelled()
        raise ToolFailure("failed", "exit_code=2", {"exit_code": 2}, "semgrep")

    monkeypatch.setattr(pipeline, "run_registered_tool", one_fails_one_is_stopped)
    result = pipeline.process_job(eng, job, store, load_registry(), load_limits(), TOOL_ROOT, NOW, parallelism=2)
    assert result == "failed:tool_failed", "a real failure must not be reported as a cancelled run"
    with eng.connect() as c:
        state, ended = c.execute(text("SELECT state, ended_at FROM review_runs")).one()
        assert (state, ended is not None) == ("failed", True), "the run row must be terminal, not left running"
        assert c.execute(text("SELECT count(*) FROM stage_runs WHERE state IN ('running','queued')")).scalar_one() == 0
        assert c.execute(text("SELECT state FROM jobs")).scalar_one() == "failed"
