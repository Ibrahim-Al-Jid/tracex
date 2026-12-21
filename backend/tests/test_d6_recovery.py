"""D6: persisted activity, committed checkpoints, fenced resume and the partial report.

The semgrep-backed tests simulate a worker crash as a ``BaseException`` out of the pipeline (the worker
died; ``process_job`` never finished, the job stays leased and is reclaimed after the lease expires).
A crash must never re-run committed work, never publish twice and never lose the record of what ran.
"""
from __future__ import annotations

import json
import shutil
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text
from tests.conftest import run_attempt
from tests.helpers import make_world, relabel_ids, scope_labels
from tests.test_pipeline_e2e import TOOL_ROOT, _setup
from tests.tool_requirements import tool_reason

from tracex.agents.models.budget import ReviewBudget
from tracex.deterministic.dispatch.runner import run_registered_tool
from tracex.engine import run as pipeline
from tracex.engine.run import _publish, process_job
from tracex.engine.stages import static as static_stage
from tracex.infrastructure.jobs import leases

NOW = datetime(2026, 1, 1, tzinfo=UTC)
LATER = NOW + timedelta(seconds=3600)
CANARY = "synthetic-provider-key-998877"
NEEDS_TOOLS = pytest.mark.skipif(not (TOOL_ROOT / "bin" / "semgrep").exists() or shutil.which("bwrap") is None,
                                 reason=tool_reason("semgrep", bubblewrap=True))
# The dependency specialist (AGT-002) only has input when the real osv-scanner ran: a test that needs it to be planned
# is skipped without it, never green on a run where "AGT-002 did not run" holds for want of a tool.
NEEDS_OSV_TOOLS = pytest.mark.skipif(
    not (TOOL_ROOT / "bin" / "semgrep").exists() or not (TOOL_ROOT / "bin" / "osv-scanner").exists() or shutil.which("bwrap") is None,
    reason=tool_reason("semgrep", "osv-scanner", bubblewrap=True))


class Crash(BaseException):
    """The worker died: not an Exception, so the pipeline's failure handling never sees it."""


def _report(eng):
    with eng.connect() as c:
        return json.loads(c.execute(text("SELECT payload_ref FROM reports")).scalar_one()[len("inline:"):])


def _reclaim(eng, worker="w2"):
    """Claim the job the crashed attempt left behind, and say what the rows say when there is none.

    A claim of ``None`` used to travel on into the pipeline and fail there on ``None.job_id``, which said nothing about
    why nothing was queued. Shard 4 reported exactly that on 2026-12-04; this names the two states that explain it.
    """
    with eng.begin() as c:
        job = leases.claim_next(c, worker, LATER, 60)
    if job is None:
        with eng.connect() as c:
            jobs = c.execute(text("SELECT state FROM jobs")).scalars().all()
            runs = c.execute(text("SELECT state FROM review_runs")).scalars().all()
        raise AssertionError(f"nothing was queued to reclaim: jobs={jobs} review_runs={runs}")
    return job


# --- budget restore (cross-attempt accounting) -----------------------------------------------------


def test_a_restored_budget_binds_the_limits_across_attempts():
    budget = ReviewBudget(12, 24_000)
    budget.restore(11, 23_000, Decimal("0.5"), 1)
    assert budget.usage.calls == 11 and budget.usage.charged_tokens == 23_000
    assert budget.reserve(1_000) is not None  # the twelfth call, to the exact token ceiling
    assert budget.reserve(1) is None  # the call limit now binds
    assert budget.exhausted


def test_a_budget_can_only_be_restored_before_its_first_request():
    budget = ReviewBudget(12, 24_000)
    budget.begin(uuid.uuid4())
    with pytest.raises(RuntimeError):
        budget.restore(1, 1)
    with pytest.raises(ValueError):
        ReviewBudget(12, 24_000).restore(-1, 0)


# --- checkpoint immutability ------------------------------------------------------------------------


def test_checkpoints_are_immutable_attempt_records(engine):
    w = make_world(engine, with_job=True)
    with engine.begin() as c:
        job = leases.claim_next(c, "w1", NOW, 60)
        from tracex.engine import recovery

        recovery.write(c, job, recovery.UNIT_STATIC_ANALYSIS, recovery.digest_of([["a"]]), {"scanned": []})
    with engine.begin() as c:
        import sqlalchemy.exc

        with pytest.raises(sqlalchemy.exc.DBAPIError):
            c.execute(text("UPDATE run_checkpoints SET state_ref='forged'"))
    with engine.begin() as c:
        import sqlalchemy.exc

        with pytest.raises(sqlalchemy.exc.DBAPIError):
            c.execute(text("DELETE FROM run_checkpoints"))
    with engine.begin() as c:  # the purge exception is the one way out, as with every immutable table
        c.execute(text("SELECT set_config('tracex.purge_project', :p, true)"), {"p": str(w["project_id"])})
        c.execute(text("DELETE FROM run_checkpoints"))
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM run_checkpoints")).scalar_one() == 0


# --- static-analysis checkpoint and resume (real tools) ---------------------------------------------


def _crash_first_publish(monkeypatch):
    real = _publish
    state = {"crashed": False}

    def crashing(*args, **kwargs):
        if not state["crashed"]:
            state["crashed"] = True
            raise Crash()
        return real(*args, **kwargs)

    monkeypatch.setattr(pipeline, "_publish", crashing)


@NEEDS_TOOLS
def test_a_reclaimed_run_resumes_from_the_committed_unit_without_re_running_the_tools(fresh_db_url, tmp_path, monkeypatch):
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    calls = {"n": 0}
    real_tool = run_registered_tool

    def counting(*args, **kwargs):
        calls["n"] += 1
        return real_tool(*args, **kwargs)

    monkeypatch.setattr(static_stage, "run_registered_tool", counting)
    _crash_first_publish(monkeypatch)
    with pytest.raises(Crash):
        process_job(run_attempt(eng, job, store))
    # one call per tool per config: semgrep once, and gitleaks once for each config it ships, the default pack and
    # the connection-URI check's own
    assert calls["n"] == 3
    job2 = _reclaim(eng)
    assert process_job(run_attempt(eng, job2, store)) == "completed"
    assert calls["n"] == 3  # the committed unit was reloaded, no tool ran twice
    with eng.connect() as c:
        # Two tool runs are recorded, semgrep and one gitleaks run, although the static unit makes three tool calls:
        # the second gitleaks config is invoked and leaves no row of its own. The count is what the tree records
        # today; the missing row is an open question, not an expectation, and the PR body names it.
        assert c.execute(text("SELECT count(*) FROM tool_runs")).scalar_one() == 2
        assert c.execute(text("SELECT count(*) FROM reports")).scalar_one() == 1
        assert c.execute(text("SELECT count(*) FROM run_checkpoints WHERE stage_id='static_analysis'")).scalar_one() == 1
    rep = _report(eng)
    assert len(rep["findings"]) == 1 and rep["findings"][0]["weakness_id"] == "WK-001"


@NEEDS_TOOLS
def test_a_resumed_run_publishes_exactly_what_a_fresh_run_publishes(fresh_db_url, tmp_path, monkeypatch):
    # Two runs of the same fixture in one database: one fresh, one crashed after the commit and resumed.
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    assert process_job(run_attempt(eng, job, store)) == "completed"
    eng2, w2, store2, job2 = _setup(fresh_db_url, tmp_path, "positive")
    _crash_first_publish(monkeypatch)
    with pytest.raises(Crash):
        process_job(run_attempt(eng2, job2, store2))
    monkeypatch.undo()
    job2b = _reclaim(eng2, worker="w3")
    assert process_job(run_attempt(eng2, job2b, store2)) == "completed"
    with eng.connect() as c:
        bodies = c.execute(text("SELECT run_id, payload_ref FROM reports ORDER BY created_at")).all()
    assert len(bodies) == 2
    fresh, resumed = (json.loads(b[1][len("inline:"):]) for b in bodies)
    assert _normalized(fresh) == _normalized(resumed)


def _normalized(rep):
    """The report with every per-run id removed: the deterministic content two runs must share.

    ``artifact_version_id`` is one of them: each run here reads its own upload, so the two reports name different rows by
    design. What has to match is the review of the files, not the row the files were stored as. A scope id is the same
    kind of value, and it is replaced by the position its scope is listed in rather than dropped: dropping it would
    leave the rollup's counts unattached, so a count that moved from one scope to another would compare equal.
    """
    drop = {"run_id", "scan_id", "generated_at", "finding_id", "occurrence_id", "id", "previous_run_id",
            "asset_id", "artifact_version_id"}

    def walk(x):
        if isinstance(x, dict):
            return {k: walk(v) for k, v in x.items() if k not in drop}
        if isinstance(x, list):
            return [walk(i) for i in x]
        return x

    return walk(relabel_ids(rep, scope_labels(rep)))


@NEEDS_TOOLS
def test_a_checkpoint_whose_committed_rows_changed_fails_loudly(fresh_db_url, tmp_path, monkeypatch):
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    _crash_first_publish(monkeypatch)
    with pytest.raises(Crash):
        process_job(run_attempt(eng, job, store))
    monkeypatch.undo()
    with eng.begin() as c:  # corruption: the committed rows no longer match the checkpoint's digest
        c.execute(text("UPDATE observations SET rule_id='forged-rule'"))
    job2 = _reclaim(eng)
    attempt = run_attempt(eng, job2, store)
    assert process_job(attempt) == "failed:internal_error"
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM reports")).scalar_one() == 0
        assert c.execute(text("SELECT state FROM review_runs")).scalar_one() == "failed"
