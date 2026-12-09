"""A worker that learns it has lost its claim stops working, and leaves the run exactly as it found it.

The fence already refuses every write of an attempt whose claim is gone, so what is at stake is not correctness but the
analyzer's time: a worker that keeps scanning while another worker runs the same review burns a sandbox for nothing.
What must not change is the state the attempt leaves behind. On main that state is "whatever it had committed before it
lost the claim, with the run still running", and the same has to be true here, so the test compares the rows at the
moment the loss is signalled against the rows after the attempt has stopped.
"""

from __future__ import annotations

import threading
from pathlib import Path

import pytest
from sqlalchemy import text
from tests.test_api_flow import NOW, env, fixture_zip, setup_project  # noqa: F401

from tracex.core.limits import load_limits
from tracex.infrastructure.jobs import leases
from tracex.intelligence.tools.registry import load_registry
from tracex.modules.reviews.pipeline import Attempt, process_job
from tracex.worker.main import keep_the_lease

_COUNTS = (
    "SELECT (SELECT count(*) FROM tool_runs WHERE project_id=:p AND run_id=:r) AS tool_runs, "
    "(SELECT count(*) FROM observations WHERE project_id=:p AND run_id=:r) AS observations, "
    "(SELECT count(*) FROM run_checkpoints WHERE project_id=:p AND run_id=:r) AS checkpoints, "
    "(SELECT count(*) FROM reports WHERE project_id=:p AND run_id=:r) AS reports"
)


def _state(eng, job) -> dict[str, object]:  # type: ignore[no-untyped-def]
    """Everything a reader can see about this run, so a comparison covers more than the run row."""
    with eng.begin() as c:  # type: ignore[union-attr]
        run = c.execute(text("SELECT state, started_at, ended_at FROM review_runs WHERE id=:r"),
                        {"r": job.run_id}).one()
        stages = c.execute(text("SELECT stage_id, state, reason FROM stage_runs "
                                "WHERE project_id=:p AND run_id=:r ORDER BY stage_id"),
                           {"p": job.project_id, "r": job.run_id}).all()
        job_row = c.execute(text("SELECT state, attempt FROM jobs WHERE id=:j"), {"j": job.job_id}).one()
        counts = c.execute(text(_COUNTS), {"p": job.project_id, "r": job.run_id}).one()
    return {"run": tuple(run), "stages": [tuple(s) for s in stages], "job": tuple(job_row), "counts": tuple(counts)}


def _queued(env):  # type: ignore[no-untyped-def]  # noqa: F811
    eng, store, login = env
    cl, h = login("a")
    pid, aid, _, _ = setup_project(cl, h, fixture_zip("positive"))
    cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers={**h, "Idempotency-Key": "lease-lost-1"})
    with eng.begin() as c:  # type: ignore[union-attr]
        job = leases.claim_next(c, "w1", NOW, 60)
    assert job is not None
    return eng, store, job


def test_a_lost_claim_stops_the_attempt_and_writes_nothing_after_it(env) -> None:  # noqa: F811
    """The attempt stops where the loss is noticed, and the rows after it are the rows at that moment."""
    eng, store, job = _queued(env)
    at_loss: list[dict[str, object]] = []

    def should_stop() -> bool:
        # What the worker's heartbeat sets. The first tool is about to run when this is first asked.
        at_loss.append(_state(eng, job))
        return True

    with pytest.raises(leases.StaleLease):
        process_job(Attempt(
                        engine=eng,
                        job=job,
                        store=store,
                        reg=load_registry(),
                        limits=load_limits(),
                        tool_root=Path("/tmp/sg"),
                        now=NOW,
                        should_stop=should_stop,
                    ))

    assert at_loss, "the attempt never asked whether it still held the claim"
    after = _state(eng, job)
    assert after == at_loss[0], "the attempt wrote after it learned the claim was gone"
    assert after["run"][0] == "running", "a lost claim is not a cancel and not a failure"
    assert after["counts"] == (0, 0, 0, 0), "a stopped attempt commits no tool run, observation, checkpoint or report"
    assert {s[1] for s in after["stages"]} <= {"queued", "running", "completed"}


def test_the_heartbeat_reports_the_claim_it_lost(env) -> None:  # noqa: F811
    """The signal comes from the only place that can know: the renewal that was refused."""
    eng, _store, job = _queued(env)
    with eng.begin() as c:  # type: ignore[union-attr]
        # What a second worker's claim does to this one: the generation moves, so this claim is stale.
        c.execute(text("UPDATE jobs SET lease_generation=lease_generation+1 WHERE id=:j"), {"j": job.job_id})
    lost, stop = threading.Event(), threading.Event()
    beat = threading.Thread(target=keep_the_lease,
                            args=(eng, job, load_limits(), lambda: NOW, stop, 0.01),
                            kwargs={"on_lost": lost.set}, daemon=True)
    beat.start()
    try:
        assert lost.wait(10), "the renewal found the claim gone and did not report it"
    finally:
        stop.set()
        beat.join(timeout=5)
