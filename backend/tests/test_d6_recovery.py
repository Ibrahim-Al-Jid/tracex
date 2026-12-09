"""D6: persisted activity, committed checkpoints, fenced resume and the partial report.

The semgrep-backed tests simulate a worker crash as a ``BaseException`` out of the pipeline (the worker
died; ``process_job`` never finished, the job stays leased and is reclaimed after the lease expires).
A crash must never re-run committed work, never publish twice and never lose the record of what ran.
"""
from __future__ import annotations

import io
import json
import shutil
import uuid
import zipfile
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from tests.conftest import alembic_config
from tests.helpers import make_world
from tests.test_pipeline_e2e import TOOL_ROOT, _setup
from tests.tool_requirements import tool_reason

from tracex.core.limits import load_limits
from tracex.deterministic.catalog import load_registry
from tracex.deterministic.dispatch.runner import run_registered_tool
from tracex.engine import run as pipeline
from tracex.engine.run import Attempt, _publish, process_job
from tracex.engine.stages import static as static_stage
from tracex.infrastructure.jobs import leases
from tracex.infrastructure.storage.objects import LocalObjectStore
from tracex.intelligence.models.budget import ReviewBudget
from tracex.intelligence.models.contracts import GATEWAY_ERROR_MESSAGES, GatewayError, GenerationResponse, Usage
from tracex.intelligence.models.gateway import ModelUsageRecord
from tracex.intelligence.models.outage import fallback
from tracex.intelligence.orchestration.units import ModelUnit
from tracex.modules.reviews import status as pub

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


def _report(eng):
    with eng.connect() as c:
        return json.loads(c.execute(text("SELECT payload_ref FROM reports")).scalar_one()[len("inline:"):])


def _response(*, code=None, outage=False):
    if code is None:
        return GenerationResponse(provider="fake", model="m1", content="bounded judgment",
                                  usage=Usage(input_tokens=10, output_tokens=5, total_tokens=15),
                                  status="completed", duration_seconds=0.2, model_calls=1, charged_tokens=15)
    message, retryable = GATEWAY_ERROR_MESSAGES[code]
    fb = fallback(code, model_calls=3, charged_tokens=6048) if outage else None
    return GenerationResponse(provider="fake", model="m1", status="error", duration_seconds=1.5,
                              error=GatewayError(code=code, message=message, retryable=retryable),
                              model_calls=3, charged_tokens=6048, fallback=fb)


def _unit(key, response, record: list | None = None, before=None):
    async def execute(budget, request_id, usage_sink):
        if record is not None:
            record.append(request_id)
        if before is not None:
            before()
        if isinstance(response, BaseException):
            raise response
        return response

    return ModelUnit(key=key, profile="d6-test-profile-v1", required=True, execute=execute)


def _plain_world(fresh_db_url, tmp_path):
    """A run whose zip holds no supported source: no tool runs, so no semgrep or bubblewrap is needed."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("notes/readme.txt", "plain text, nothing to analyse")
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    w = make_world(eng, with_job=True)
    store = LocalObjectStore(tmp_path / "obj")
    key = f"projects/{w['project_id']}/artifacts/a.zip"
    so = store.put(key, buf.getvalue())
    with eng.begin() as c:
        art = c.execute(text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,'zip','x') RETURNING id"),
                        {"p": w["project_id"], "a": w["asset_id"]}).scalar_one()
        c.execute(text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
                       "VALUES (:p,:a,:k,:v,:d,:s)"),
                  {"p": w["project_id"], "a": art, "k": key, "v": so.version, "d": so.digest, "s": so.size})
        job = leases.claim_next(c, "w1", NOW, 60)
    return eng, w, store, job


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


# --- model unit outcomes (no tool runs needed) -------------------------------------------------------


def test_a_completed_unit_records_activity_coverage_and_an_empty_fallback_list(fresh_db_url, tmp_path):
    eng, w, store, job = _plain_world(fresh_db_url, tmp_path)
    state = process_job(Attempt(engine=eng, job=job, store=store, reg=load_registry(), limits=load_limits(), tool_root=TOOL_ROOT, now=NOW,
                        model_units=[_unit("source-review", _response())]))
    assert state == "completed"
    with eng.connect() as c:
        row = c.execute(text("SELECT state, reason, unit_id, attempt, profile_version FROM agent_runs")).one()
        assert tuple(row) == ("completed", None, "source-review", 1, "d6-test-profile-v1")
        cov = c.execute(text("SELECT state, reason FROM coverage_records WHERE check_id='specialist:source-review'")).one()
        assert tuple(cov) == ("executed", None)
    rep = _report(eng)
    assert rep["fallbacks"] == [] and rep["partial"] is False
    assert any("specialist" in rec["check_id"] for rec in rep["coverage"]["records"])


def test_an_outage_falls_back_the_static_results_stand_and_coverage_says_what_ran(fresh_db_url, tmp_path, caplog):
    eng, w, store, job = _plain_world(fresh_db_url, tmp_path)
    # TRX-04 at this layer: a provider error whose text is not the fixed message for its code cannot
    # even be constructed, so provider text (a leaked key, a stack line) has no path into the record.
    message, retryable = GATEWAY_ERROR_MESSAGES["unavailable"]
    with pytest.raises(ValueError):
        GatewayError(code="unavailable", message=f"{message}: {CANARY}", retryable=retryable)
    with caplog.at_level("DEBUG"):
        state = process_job(Attempt(
                                engine=eng,
                                job=job,
                                store=store,
                                reg=load_registry(),
                                limits=load_limits(),
                                tool_root=TOOL_ROOT,
                                now=NOW,
                                model_units=[_unit("source-review", _response(code="unavailable", outage=True))],
                            ))
    assert state == "partial"
    with eng.connect() as c:
        assert c.execute(text("SELECT state, reason FROM agent_runs")).one() == ("failed", "unavailable")
        cov = c.execute(text("SELECT state, reason FROM coverage_records WHERE check_id='specialist:source-review'")).one()
        assert cov.state == "failed" and cov.reason == GATEWAY_ERROR_MESSAGES["unavailable"][0]
    rep = _report(eng)
    assert rep["status"] == "partial" and rep["partial"] is True
    assert rep["fallbacks"] == [{"unit": "source-review", "reason": "unavailable", "degraded": True,
                                 "message": GATEWAY_ERROR_MESSAGES["unavailable"][0],
                                 "model_calls": 3, "charged_tokens": 6048}]
    assert any("specialist:source-review" in line for line in rep["limitations"])
    # TRX-04: no provider text in the report or the logs - only the fixed safe words.
    blob = json.dumps(rep) + caplog.text
    assert CANARY not in blob


def test_a_definitive_failure_records_the_unit_without_a_fallback(fresh_db_url, tmp_path):
    eng, w, store, job = _plain_world(fresh_db_url, tmp_path)
    state = process_job(Attempt(engine=eng, job=job, store=store, reg=load_registry(), limits=load_limits(), tool_root=TOOL_ROOT, now=NOW,
                        model_units=[_unit("source-review", _response(code="invalid"))]))
    assert state == "partial"
    with eng.connect() as c:
        assert c.execute(text("SELECT state, reason FROM agent_runs")).one() == ("failed", "invalid")
        assert c.execute(text("SELECT state FROM coverage_records WHERE check_id='specialist:source-review'")).scalar_one() == "failed"
    rep = _report(eng)
    assert rep["fallbacks"] == [] and rep["partial"] is True


def test_an_exhausted_budget_records_budget_limited_coverage(fresh_db_url, tmp_path):
    eng, w, store, job = _plain_world(fresh_db_url, tmp_path)
    state = process_job(Attempt(engine=eng, job=job, store=store, reg=load_registry(), limits=load_limits(), tool_root=TOOL_ROOT, now=NOW,
                        model_units=[_unit("source-review", _response(code="budget_exceeded"))]))
    assert state == "partial"
    with eng.connect() as c:
        cov = c.execute(text("SELECT state, reason FROM coverage_records WHERE check_id='specialist:source-review'")).one()
        assert cov.state == "budget_limited" and cov.reason == GATEWAY_ERROR_MESSAGES["budget_exceeded"][0]


def test_a_committed_unit_is_never_re_dispatched_on_resume(fresh_db_url, tmp_path):
    eng, w, store, job = _plain_world(fresh_db_url, tmp_path)
    seen: list = []
    units = [_unit("source-review", _response(), record=seen)]
    real_publish = pipeline._publish

    def crashing_publish(*args, **kwargs):
        raise Crash()

    pipeline._publish = crashing_publish
    try:
        with pytest.raises(Crash):
            attempt = Attempt(engine=eng, job=job, store=store, reg=load_registry(), limits=load_limits(),
                              tool_root=TOOL_ROOT, now=NOW, model_units=units)
            process_job(attempt)
    finally:
        pipeline._publish = real_publish
    assert len(seen) == 1
    job2 = _reclaim(eng)
    state = process_job(Attempt(
                            engine=eng,
                            job=job2,
                            store=store,
                            reg=load_registry(),
                            limits=load_limits(),
                            tool_root=TOOL_ROOT,
                            now=NOW,
                            model_units=units,
                        ))
    assert state == "completed"
    assert len(seen) == 1  # the unit's checkpoint committed, so the model was not called again
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM agent_runs WHERE unit_id='source-review'")).scalar_one() == 1
        assert c.execute(text("SELECT count(*) FROM run_checkpoints")).scalar_one() == 2  # static analysis + the unit


def test_a_resumed_attempt_cannot_respend_what_a_crashed_attempt_charged(fresh_db_url, tmp_path):
    eng, w, store, job = _plain_world(fresh_db_url, tmp_path)
    _crash_first_publish_once = {"crashed": False}
    real_publish = pipeline._publish

    def crashing_publish(*args, **kwargs):
        if not _crash_first_publish_once["crashed"]:
            _crash_first_publish_once["crashed"] = True
            raise Crash()
        return real_publish(*args, **kwargs)

    charged: list = []

    async def charge_one_call(budget, request_id, usage_sink):
        assert budget.begin(request_id) is True
        assert budget.reserve(15, request_id) is not None
        usage_sink(ModelUsageRecord(request_id=request_id, provider="fake", model="m1", status="completed",
                                    error_code=None, input_tokens=10, output_tokens=5, charged_tokens=15,
                                    cost=None, duration_seconds=0.2))
        return _response()

    async def record_budget(budget, request_id, usage_sink):
        charged.append((budget.usage.calls, budget.usage.charged_tokens))
        return _response()

    committed = ModelUnit(key="source-review", profile="d6-test-profile-v1", required=True, execute=charge_one_call)
    pipeline._publish = crashing_publish
    try:
        with pytest.raises(Crash):
            attempt = Attempt(engine=eng, job=job, store=store, reg=load_registry(), limits=load_limits(),
                              tool_root=TOOL_ROOT, now=NOW, model_units=[committed])
            process_job(attempt)
    finally:
        pipeline._publish = real_publish
    job2 = _reclaim(eng)
    resumed = ModelUnit(key="framework-review", profile="d6-test-profile-v1", required=True, execute=record_budget)
    state = process_job(Attempt(
                            engine=eng,
                            job=job2,
                            store=store,
                            reg=load_registry(),
                            limits=load_limits(),
                            tool_root=TOOL_ROOT,
                            now=NOW,
                            model_units=[resumed],
                        ))
    assert state == "completed"
    # the resumed attempt's budget starts from the crashed attempt's durable model_usage: one call, 15 tokens
    assert charged == [(1, 15)]


def test_a_crash_mid_unit_redispatches_with_the_same_request_id_and_a_new_attempt(fresh_db_url, tmp_path):
    eng, w, store, job = _plain_world(fresh_db_url, tmp_path)
    seen: list = []

    def die_on_first_dispatch():
        if len(seen) == 1:  # record.append ran first, so this is the first dispatch only
            raise Crash()

    units = [_unit("source-review", _response(), record=seen, before=die_on_first_dispatch)]
    with pytest.raises(Crash):
        process_job(Attempt(
                        engine=eng,
                        job=job,
                        store=store,
                        reg=load_registry(),
                        limits=load_limits(),
                        tool_root=TOOL_ROOT,
                        now=NOW,
                        model_units=units,
                    ))
    job2 = _reclaim(eng)
    state = process_job(Attempt(
                            engine=eng,
                            job=job2,
                            store=store,
                            reg=load_registry(),
                            limits=load_limits(),
                            tool_root=TOOL_ROOT,
                            now=NOW,
                            model_units=units,
                        ))
    assert state == "completed"
    assert len(seen) == 2 and seen[0] == seen[1]  # one stable request id per (run, unit) across attempts
    with eng.connect() as c:
        rows = c.execute(text("SELECT attempt, state, reason FROM agent_runs WHERE unit_id='source-review' "
                              "ORDER BY attempt")).all()
        # the interrupted attempt is recorded as what it was, not left "running" for ever
        assert [(r.attempt, r.state, r.reason) for r in rows] == [(1, "failed", "internal_error"), (2, "completed", None)]


def test_a_cancel_during_a_unit_ends_the_run_cancelled_with_no_report(fresh_db_url, tmp_path):
    eng, w, store, job = _plain_world(fresh_db_url, tmp_path)

    def cancel_run():
        with eng.begin() as c:
            c.execute(text("UPDATE review_runs SET state='cancelled', ended_at=now()"))

    state = process_job(Attempt(engine=eng, job=job, store=store, reg=load_registry(), limits=load_limits(), tool_root=TOOL_ROOT, now=NOW,
                        model_units=[_unit("source-review", _response(), before=cancel_run)]))
    assert state == "cancelled"
    with eng.connect() as c:
        assert c.execute(text("SELECT state FROM agent_runs")).scalar_one() == "cancelled"
        assert c.execute(text("SELECT count(*) FROM reports")).scalar_one() == 0
        open_stages = c.execute(text("SELECT count(*) FROM stage_runs WHERE state IN ('queued','running')")).scalar_one()
        assert open_stages == 0


def test_a_local_fault_in_a_unit_fails_the_run_and_never_falls_back(fresh_db_url, tmp_path):
    eng, w, store, job = _plain_world(fresh_db_url, tmp_path)

    def bug():
        raise KeyError("ours")

    state = process_job(Attempt(engine=eng, job=job, store=store, reg=load_registry(), limits=load_limits(), tool_root=TOOL_ROOT, now=NOW,
                        model_units=[_unit("source-review", _response(), before=bug)]))
    assert state == "failed:internal_error"
    with eng.connect() as c:
        assert c.execute(text("SELECT state, reason FROM agent_runs")).one() == ("failed", "internal_error")
        assert c.execute(text("SELECT count(*) FROM reports")).scalar_one() == 0


def test_the_status_projection_shows_persisted_unit_activity(fresh_db_url, tmp_path):
    eng, w, store, job = _plain_world(fresh_db_url, tmp_path)
    process_job(Attempt(engine=eng, job=job, store=store, reg=load_registry(), limits=load_limits(), tool_root=TOOL_ROOT, now=NOW,
                model_units=[_unit("source-review", _response(code="unavailable", outage=True))]))
    with eng.connect() as c:
        rows = c.execute(text("SELECT unit_id, profile_version, state, reason, attempt, created_at, updated_at "
                              "FROM agent_runs WHERE unit_id IS NOT NULL ORDER BY unit_id, attempt")).all()
    view = pub.unit_view("source-review", list(rows))
    assert view["unit"] == "source-review" and view["label"] == "d6-test-profile-v1"
    assert view["state"] == "failed" and view["reason_code"] == "unavailable"
    assert view["message"] == GATEWAY_ERROR_MESSAGES["unavailable"][0] and view["attempts"] == 1
    assert pub.unit_message("failed", "some internal detail /etc/shadow") == pub.REASON_MESSAGES["internal_error"]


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
        process_job(Attempt(engine=eng, job=job, store=store, reg=load_registry(), limits=load_limits(), tool_root=TOOL_ROOT, now=NOW))
    assert calls["n"] == 2  # one call per tool in the static unit: semgrep and gitleaks
    job2 = _reclaim(eng)
    assert process_job(Attempt(
                           engine=eng,
                           job=job2,
                           store=store,
                           reg=load_registry(),
                           limits=load_limits(),
                           tool_root=TOOL_ROOT,
                           now=NOW,
                       )) == "completed"
    assert calls["n"] == 2  # the committed unit was reloaded, neither tool ran twice
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM tool_runs")).scalar_one() == 2
        assert c.execute(text("SELECT count(*) FROM reports")).scalar_one() == 1
        assert c.execute(text("SELECT count(*) FROM run_checkpoints WHERE stage_id='static_analysis'")).scalar_one() == 1
    rep = _report(eng)
    assert len(rep["findings"]) == 1 and rep["findings"][0]["weakness_id"] == "WK-001"


@NEEDS_TOOLS
def test_a_resumed_run_publishes_exactly_what_a_fresh_run_publishes(fresh_db_url, tmp_path, monkeypatch):
    # Two runs of the same fixture in one database: one fresh, one crashed after the commit and resumed.
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    assert process_job(Attempt(
                           engine=eng,
                           job=job,
                           store=store,
                           reg=load_registry(),
                           limits=load_limits(),
                           tool_root=TOOL_ROOT,
                           now=NOW,
                       )) == "completed"
    eng2, w2, store2, job2 = _setup(fresh_db_url, tmp_path, "positive")
    _crash_first_publish(monkeypatch)
    with pytest.raises(Crash):
        process_job(Attempt(engine=eng2, job=job2, store=store2, reg=load_registry(), limits=load_limits(), tool_root=TOOL_ROOT, now=NOW))
    monkeypatch.undo()
    job2b = _reclaim(eng2, worker="w3")
    assert process_job(Attempt(
                           engine=eng2,
                           job=job2b,
                           store=store2,
                           reg=load_registry(),
                           limits=load_limits(),
                           tool_root=TOOL_ROOT,
                           now=NOW,
                       )) == "completed"
    with eng.connect() as c:
        bodies = c.execute(text("SELECT run_id, payload_ref FROM reports ORDER BY created_at")).all()
    assert len(bodies) == 2
    fresh, resumed = (json.loads(b[1][len("inline:"):]) for b in bodies)
    assert _normalized(fresh) == _normalized(resumed)


def _normalized(rep):
    """The report with every per-run id removed: the deterministic content two runs must share.

    ``artifact_version_id`` is one of them: each run here reads its own upload, so the two reports name different rows by
    design. What has to match is the review of the files, not the row the files were stored as.
    """
    drop = {"run_id", "scan_id", "generated_at", "finding_id", "occurrence_id", "id", "previous_run_id",
            "scope_id", "asset_id", "artifact_version_id"}

    def walk(x):
        if isinstance(x, dict):
            return {k: walk(v) for k, v in x.items() if k not in drop}
        if isinstance(x, list):
            return [walk(i) for i in x]
        return x

    return walk(rep)


@NEEDS_TOOLS
def test_a_checkpoint_whose_committed_rows_changed_fails_loudly(fresh_db_url, tmp_path, monkeypatch):
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    _crash_first_publish(monkeypatch)
    with pytest.raises(Crash):
        process_job(Attempt(engine=eng, job=job, store=store, reg=load_registry(), limits=load_limits(), tool_root=TOOL_ROOT, now=NOW))
    monkeypatch.undo()
    with eng.begin() as c:  # corruption: the committed rows no longer match the checkpoint's digest
        c.execute(text("UPDATE observations SET rule_id='forged-rule'"))
    job2 = _reclaim(eng)
    attempt = Attempt(engine=eng, job=job2, store=store, reg=load_registry(), limits=load_limits(),
                      tool_root=TOOL_ROOT, now=NOW)
    assert process_job(attempt) == "failed:internal_error"
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM reports")).scalar_one() == 0
        assert c.execute(text("SELECT state FROM review_runs")).scalar_one() == "failed"
