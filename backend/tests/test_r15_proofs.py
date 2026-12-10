"""Tests added after the rebase onto 1d7ec54, for behaviour the review fixes put in place and nothing pinned.

Each test says which single change makes it fail.
"""
from __future__ import annotations

from collections import Counter

import pytest
from sqlalchemy import text
from tests.test_d5_specialists import _proposing
from tests.test_d6_recovery import NEEDS_TOOLS, Crash, _reclaim
from tests.test_pipeline_e2e import _setup
from tests.test_r15_resume import _run

from tracex.agents.runtime import RunModel
from tracex.core.model_contracts import GenerationResponse
from tracex.engine import run as pipeline
from tracex.seam import SpecialistSeam


@NEEDS_TOOLS
def test_h2_the_dead_attempt_is_closed_when_the_next_one_starts_not_only_at_publish(fresh_db_url, tmp_path):
    """Fails if _record_run closes only 'queued' rows of the unit: the dead 'running' row then lives until _publish
    sweeps it, and this test looks at the table while the second attempt's call is in flight."""
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    calls: Counter = Counter()
    seen: list[list[tuple[int, str]]] = []
    script = _proposing("uncertain")

    def make(_rid, _budget):
        async def gen(request, _rid2, _cancel):
            agent = request.metadata["agent"]
            if agent == "AGT-003":
                if calls["crashed"] == 0:
                    calls["crashed"] += 1
                    raise Crash()
                with eng.connect() as c:
                    seen.append([(r.attempt, r.state) for r in c.execute(text(
                        "SELECT attempt, state FROM agent_runs WHERE agent_id='AGT-003' ORDER BY attempt")).all()])
            return GenerationResponse(provider="fake", model="m", content=script(agent, request.messages[-1].content),
                                      status="completed", duration_seconds=0.0, charged_tokens=100, model_calls=1)
        return gen

    seam = SpecialistSeam(make, RunModel("fake", "m"), share_code=True)
    with pytest.raises(Crash):
        _run(eng, job, store, seam)
    assert _run(eng, _reclaim(eng), store, seam) == "completed"
    assert seen, "the reviewer ran on the second attempt"
    first_attempt_during_second = [st for at, st in seen[0] if at == 1]
    assert first_attempt_during_second == ["failed"], seen[0]
    assert (2, "running") in seen[0]


# --- M9 and the restore presumption: no tools, no sandbox ------------------------------------------------------

import json  # noqa: E402

from tests.helpers import make_world  # noqa: E402
from tests.test_foundation_units import NOW  # noqa: E402

from tracex.core.limits import load_limits  # noqa: E402
from tracex.engine.run import _restored_budget  # noqa: E402
from tracex.infrastructure.jobs import leases  # noqa: E402
from tracex.modules.reviews import stages as stage_rows  # noqa: E402


def _dead_row(engine, job, *, state, usage=None, restore_tokens=0, unit="d5:AGT-003:review"):
    with engine.begin() as c:
        stage_rows.ensure(c, job.project_id, job.run_id)
        stage = c.execute(text("SELECT id FROM stage_runs WHERE run_id=:r AND stage_id='validation'"), {"r": job.run_id}).scalar_one()
        c.execute(text("INSERT INTO agent_runs(project_id,run_id,stage_run_id,profile_version,budget,state,usage,agent_id,task_key,"
                       "unit_id,attempt) VALUES (:p,:r,:s,'v1',CAST(:b AS jsonb),:st,CAST(:u AS jsonb),'AGT-003','review',:un,1)"),
                  {"p": job.project_id, "r": job.run_id, "s": stage, "st": state, "un": unit,
                   "b": json.dumps({"max_calls": 2, "max_tokens": 1000, "restore_tokens": restore_tokens}),
                   "u": json.dumps(usage or {})})


def _job(engine):
    make_world(engine, with_job=True)
    with engine.begin() as c:
        return leases.claim_next(c, "w1", NOW, 60)


def test_m9_a_dead_open_row_with_no_usage_row_is_presumed_to_have_made_one_call_at_its_reserve(engine):
    """Fails if the restore does not charge a call for a dead open row (the `calls += 1`), or charges its tokens wrongly."""
    job = _job(engine)
    limits = load_limits()
    share = limits.total_tokens_per_review // limits.model_calls_per_review
    _dead_row(engine, job, state="running", restore_tokens=share)
    usage = _restored_budget(engine, job, limits).usage
    assert usage.calls == 1, "one dispatched call is presumed, not zero and not the whole pool"
    assert usage.charged_tokens == share, "charged at one call's share of the review, not the whole remaining pool"


def test_m9_a_row_that_ended_without_a_usage_row_charges_nothing_on_restore(engine):
    """The presumption is only for a row left open by a dead worker: a row that ended cleanly made no call."""
    job = _job(engine)
    _dead_row(engine, job, state="failed", restore_tokens=500)
    usage = _restored_budget(engine, job, load_limits()).usage
    assert (usage.calls, usage.charged_tokens) == (0, 0)


# --- M10: the thread hook and a third-party logger that keeps its own handler -----------------------------------

import io  # noqa: E402
import logging  # noqa: E402
import sys  # noqa: E402
import threading  # noqa: E402

from tracex.infrastructure.observability import logging as obslog  # noqa: E402

SECRET = "TXCANARY-thread-secret-1234"


def test_m10_an_uncaught_exception_in_a_thread_prints_its_type_and_never_its_text(monkeypatch, capsys):
    """Fails if install_safe_excepthooks leaves threading.excepthook alone: Python's default would print the text."""
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    obslog.install_safe_excepthooks()
    assert threading.excepthook is not threading.__excepthook__

    def boom():
        raise RuntimeError(f"failed with {SECRET}")

    t = threading.Thread(target=boom, name="worker-x")
    t.start()
    t.join()
    err = capsys.readouterr().err
    assert "RuntimeError" in err and "worker-x" in err
    assert SECRET not in err and "Traceback" not in err


def test_m10_a_third_party_logger_with_its_own_non_propagating_handler_is_scrubbed(monkeypatch):
    """The record is scrubbed when it is created, so a handler the root configuration never reaches still gets clean text.
    Fails if the scrubbing record factory is not installed by configure_logging."""
    monkeypatch.setattr(obslog, "_installed", False)
    monkeypatch.setattr(logging, "getLogRecordFactory", logging.getLogRecordFactory)
    previous_factory = logging.getLogRecordFactory()
    root_handlers = list(logging.getLogger().handlers)
    try:
        obslog.configure_logging("INFO", stream=io.StringIO())
        sink = io.StringIO()
        lib = logging.getLogger("some.vendor.sdk")
        handler = logging.StreamHandler(sink)
        lib.addHandler(handler)
        lib.propagate = False
        lib.setLevel(logging.INFO)
        lib.info("request failed with key %s", SECRET)
        lib.info(f"fstring failed with {SECRET}")
        out = sink.getvalue()
        assert "request failed" in out and "fstring failed" in out
        assert SECRET not in out
        lib.removeHandler(handler)
    finally:
        logging.setLogRecordFactory(previous_factory)
        logging.getLogger().handlers[:] = root_handlers


# --- L6: the call-limit clause of ReviewBudget.reserve ------------------------------------------------------------

from tracex.agents.models.budget import ReviewBudget  # noqa: E402


def test_l6_reserve_refuses_on_the_call_limit_even_when_tokens_are_left_and_says_why():
    """Fails if the call-limit clause is removed from the reserve path: the second call would be granted."""
    budget = ReviewBudget(1, 10_000)
    assert budget.reserve(100) is not None
    assert budget.reserve(100) is None
    assert budget.try_reserve(100) == "call_limit"
    assert budget.remaining_tokens == 9_900, "a refused reserve charges nothing"


def test_l6_reserve_refuses_on_the_token_limit_and_a_stopped_budget():
    budget = ReviewBudget(5, 250)
    assert budget.reserve(200) is not None
    assert budget.try_reserve(100) == "token_limit"
    budget.stop()
    assert budget.try_reserve(1) == "stopped"


# --- M5: reviewer coverage says what was actually reviewed ---------------------------------------------------------

from tracex.engine.stages import validation as an  # noqa: E402


def test_m5_everything_reviewed_is_executed_with_no_reason():
    """Fails if the all-reviewed shortcut is dropped: the budget or partial branch would then speak for a full review."""
    assert an._reviewer_coverage(3, 3, []) == ("executed", None)


def test_m5_nothing_reviewed_for_budget_is_budget_limited_and_for_invalid_output_is_failed():
    assert an._reviewer_coverage(3, 0, [an.R_BUDGET, an.R_BUDGET, an.R_BUDGET]) == ("budget_limited", an.R_BUDGET)
    assert an._reviewer_coverage(3, 0, ["invalid", an.R_BUDGET]) == ("failed", "invalid")
    assert an._reviewer_coverage(2, 0, [an.R_CANCELLED, an.R_CANCELLED]) == ("failed", an.R_CANCELLED), "a stop before any call"


def test_m5_a_partial_review_never_reports_a_full_one():
    # budget ran out after one of three: budget_limited, and the reason is the budget
    assert an._reviewer_coverage(3, 1, ["invalid", an.R_BUDGET]) == ("budget_limited", an.R_BUDGET)
    # one candidate came back invalid: not budget_limited, and the reason says the review was partial, not complete
    assert an._reviewer_coverage(3, 2, ["invalid"]) == ("executed", an.R_PARTIAL_REVIEW)
    # a stop request broke the loop after the first candidate: the cancelled reason is not a budget reason
    assert an._reviewer_coverage(3, 1, [an.R_CANCELLED, an.R_CANCELLED]) == ("executed", an.R_PARTIAL_REVIEW)


# --- M1: stage rows are truthful on the empty-tools path (no sandbox needed) --------------------------------------

from tests.test_pipeline_e2e import _plain_world  # noqa: E402

from tracex.deterministic.catalog import load_registry  # noqa: E402
from tracex.engine.run import Attempt, process_job  # noqa: E402


def _stage_states(eng):
    with eng.connect() as c:
        return dict(c.execute(text("SELECT stage_id, state FROM stage_runs")).all())


def _seam_none():
    async def gen(request, _rid, _cancel):
        raise AssertionError("no candidate exists, so no model call is made")
    return SpecialistSeam(lambda _r, _b: gen, RunModel("fake", "m"), share_code=True)


def test_m1_a_run_with_no_installed_tools_leaves_no_open_stage(fresh_db_url, tmp_path):
    """Fails if close-out leaves a stage running when the tools that applied could not be executed.

    The tree holds one text file and no supported source. The secrets checks read every file in a snapshot, so they
    apply to it, and with no binaries under `tool_root` they cannot run: the run is `partial`, and the coverage
    records say which checks did not run and why. That is the honest answer and it is the case this holds: a run
    that could not do part of its work still closes every stage and still publishes a report.
    """
    eng, w, store, job = _plain_world(fresh_db_url, tmp_path)
    state = process_job(Attempt(
                            engine=eng,
                            job=job,
                            store=store,
                            reg=load_registry(),
                            limits=load_limits(),
                            tool_root=tmp_path,
                            now=NOW,
                            specialists=_seam_none(),
                        ))
    assert state == "partial"
    states = _stage_states(eng)
    assert set(states) == set(stage_rows.STAGE_IDS)
    assert not {s for s, v in states.items() if v in ("queued", "running")}, states
    assert states["validation"] == "completed" and states["report"] == "completed"
    with eng.connect() as c:
        failed = dict(c.execute(text("SELECT check_id, state FROM coverage_records")).all())
    assert failed["CAP-WK-025-aws-access-token"] == "failed"
    assert failed["CAP-WK-001-express-session"] == "not_applicable"


def test_m1_a_failure_after_analysis_leaves_no_running_stage(fresh_db_url, tmp_path, monkeypatch):
    """Fails if close-out leaves the validation stage running when the publish step raises an untyped exception."""
    eng, w, store, job = _plain_world(fresh_db_url, tmp_path)

    def broken(*a, **k):
        raise ValueError("boom inside publish")

    monkeypatch.setattr(pipeline, "_publish", broken)
    state = process_job(Attempt(
                            engine=eng,
                            job=job,
                            store=store,
                            reg=load_registry(),
                            limits=load_limits(),
                            tool_root=tmp_path,
                            now=NOW,
                            specialists=_seam_none(),
                        ))
    assert state.startswith("failed")
    states = _stage_states(eng)
    assert not {s for s, v in states.items() if v in ("queued", "running")}, states
    assert states["validation"] == "failed", "the stage that was running when it broke is the one marked failed"
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM reports")).scalar_one() == 0
