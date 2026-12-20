"""The run, its stages and its report are stamped with the attempt clock, not with the moment the job was claimed
(ERR-16).

``Attempt.now`` is when the worker claimed the job, and every run, stage and report timestamp was written from it, so a
review that took an hour recorded every stage as starting in its first second and a report generated an hour after the
claim carried the claim's time. The driver already carries the attempt clock - the worker passes one, and the review's
wall-clock bound is read against it - and this pins that the rows are written from it, at the moment they are written.

A caller that passes no clock keeps the fixed ``now`` it always had, which is why the whole existing suite still reads
the same timestamps; the second test pins that fallback so it cannot quietly become "no time at all".
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from tests.test_api_flow import NOW, env, fixture_zip, setup_project  # noqa: F401

from tracex.core.limits import load_limits
from tracex.deterministic.catalog import load_registry
from tracex.deterministic.dispatch.failure import ToolCancelled
from tracex.engine import run as pipeline
from tracex.engine.run import Attempt, process_job
from tracex.infrastructure.jobs import leases

LATER = NOW + timedelta(hours=24, minutes=7, seconds=30)  # a day and seven minutes into the attempt


class _Clock:
    """An attempt clock that has moved on from the claim, as a real one has by the time a stage is written."""

    def __init__(self, at: datetime) -> None:
        self.at = at
        self.reads = 0

    def __call__(self) -> datetime:
        self.reads += 1
        return self.at


def _queued(env):  # type: ignore[no-untyped-def]  # noqa: F811
    eng, store, login = env
    cl, h = login("a")
    pid, aid, _, _ = setup_project(cl, h, fixture_zip("positive"))
    cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers={**h, "Idempotency-Key": "clock-stamps-1"})
    with eng.begin() as c:
        job = leases.claim_next(c, "w1", NOW, 60)
    assert job is not None
    return eng, store, job


def _stamps(eng, job) -> dict[str, object]:  # type: ignore[no-untyped-def]
    with eng.begin() as c:
        run = c.execute(text("SELECT started_at, ended_at FROM review_runs WHERE id=:r"), {"r": job.run_id}).one()
        stages = c.execute(text("SELECT stage_id, started_at, ended_at FROM stage_runs "
                                "WHERE project_id=:p AND run_id=:r"), {"p": job.project_id, "r": job.run_id}).all()
        report = c.execute(text("SELECT payload_ref, report_date FROM reports WHERE project_id=:p AND run_id=:r"),
                           {"p": job.project_id, "r": job.run_id}).one()
    body = json.loads(report.payload_ref[len("inline:"):])
    return {"run": tuple(run), "stages": [tuple(s) for s in stages], "generated_at": body["generated_at"],
            "report_date": str(report.report_date)}


def test_every_row_the_attempt_writes_is_stamped_with_the_attempt_clock(env) -> None:  # noqa: F811
    eng, store, job = _queued(env)
    clock = _Clock(LATER)
    state = process_job(Attempt(engine=eng, job=job, store=store, reg=load_registry(), limits=load_limits(),
                                tool_root=None, now=NOW, clock=clock))  # type: ignore[arg-type]
    assert state in ("completed", "partial"), state
    stamps = _stamps(eng, job)
    started, ended = stamps["run"]  # type: ignore[misc]
    assert started.astimezone(UTC) == LATER and ended.astimezone(UTC) == LATER, (started, ended)
    for stage_id, stage_started, stage_ended in stamps["stages"]:  # type: ignore[misc]
        for stamp in (stage_started, stage_ended):
            assert stamp is None or stamp.astimezone(UTC) == LATER, (stage_id, stamp)
    assert stamps["generated_at"] == LATER.isoformat(), stamps["generated_at"]
    # The report's date follows the clock too, which is what makes a review that ran past midnight land on its own day.
    assert stamps["report_date"] == LATER.date().isoformat(), stamps["report_date"]
    assert stamps["report_date"] != NOW.date().isoformat(), stamps["report_date"]
    assert clock.reads > 0


def test_without_a_clock_the_attempt_still_stamps_the_claim_time(env) -> None:  # noqa: F811
    """The fallback the whole existing suite relies on: no clock means the fixed `now`, as before."""
    eng, store, job = _queued(env)
    state = process_job(Attempt(engine=eng, job=job, store=store, reg=load_registry(), limits=load_limits(),
                                tool_root=None, now=NOW))  # type: ignore[arg-type]
    assert state in ("completed", "partial"), state
    stamps = _stamps(eng, job)
    started, ended = stamps["run"]  # type: ignore[misc]
    assert started.astimezone(UTC) == NOW and ended.astimezone(UTC) == NOW, (started, ended)
    assert stamps["generated_at"] == NOW.isoformat(), stamps["generated_at"]
    assert stamps["report_date"] == NOW.date().isoformat(), stamps["report_date"]


def test_a_stop_recorded_beside_a_cancel_stamps_the_cancelled_run_from_the_clock(env, caplog) -> None:  # noqa: F811
    """The path where a stop landed and what was raised is the stop itself: the run ends cancelled, stamped from the clock.

    Without this the line that closes a run this way was never executed by any test, which the patch gate reported as one
    uncovered added line: a cancellation nobody exercises is a cancellation nobody has checked.
    """
    eng, store, job = _queued(env)
    clock = _Clock(LATER)

    def cut_off(*_args, **_kwargs):  # noqa: ANN002, ANN003, ANN202
        raise ToolCancelled()

    original_run = pipeline.static_stage.run
    pipeline.static_stage.run = cut_off
    original_stop = pipeline._stop_asked_for
    pipeline._stop_asked_for = lambda *_a, **_k: True
    try:
        state = process_job(Attempt(engine=eng, job=job, store=store, reg=load_registry(), limits=load_limits(),
                                    tool_root=None, now=NOW, clock=clock))  # type: ignore[arg-type]
    finally:
        pipeline.static_stage.run = original_run
        pipeline._stop_asked_for = original_stop

    assert state == "cancelled"
    # The branch this test exists for is the one that reads a recorded stop beside an exception that is the stop itself;
    # its log line is how the test knows it went that way rather than through the plain cancel path.
    assert any("run cancelled instead" in record.getMessage() for record in caplog.records), \
        [record.getMessage() for record in caplog.records]
    with eng.begin() as c:
        row = c.execute(text("SELECT state, ended_at FROM review_runs WHERE id=:r"), {"r": job.run_id}).one()
    assert row.state == "cancelled"
    assert row.ended_at.astimezone(UTC) == LATER, "the cancelled run was stamped with the claim time"
