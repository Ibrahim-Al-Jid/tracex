"""A job that cannot finish must stop being retried, and its run must stop looking queued.

Two ways a job used to come back for ever: a worker that dies before finishing leaves the lease to expire, and
nothing capped the number of times it was reclaimed; and a registry that fails validation raised from outside the
pipeline's handler, so the run was never marked failed and the job was handed out again on the next pass.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import text
from tests.test_api_flow import env, setup_project, zip_bytes  # noqa: F401

from tracex.core.limits import load_limits
from tracex.deterministic.catalog import load_registry
from tracex.engine import run as pipeline
from tracex.engine.run import Attempt, abandon, process_job
from tracex.infrastructure.jobs import leases
from tracex.infrastructure.storage.objects import LocalObjectStore

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def _queued(env) -> tuple[object, leases.ClaimedJob]:  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    r = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers={**h, "Idempotency-Key": "attempt-cap-1"})
    assert r.status_code == 202
    with eng.begin() as c:  # type: ignore[union-attr]
        job = leases.claim_next(c, "w1", T0, 1)
    assert job is not None
    return eng, job


def test_a_job_that_used_its_attempts_is_failed_instead_of_reclaimed(env):  # noqa: F811
    eng, job = _queued(env)
    with eng.begin() as c:  # every earlier attempt was lost to a worker that never finished
        c.execute(text("UPDATE jobs SET attempt=:a WHERE id=:id"), {"a": leases.MAX_ATTEMPTS, "id": job.job_id})
    later = T0 + timedelta(seconds=5)  # the lease has expired and the next claim would be one attempt too many
    with eng.begin() as c:
        exhausted = leases.claim_next(c, "w2", later, 1)
        assert isinstance(exhausted, leases.Exhausted)  # the queue says what it found; the caller closes it
        abandon(c, exhausted, later)
    with eng.connect() as c:
        state = c.execute(text("SELECT state FROM jobs WHERE id=:id"), {"id": job.job_id}).scalar_one()
        run = c.execute(text("SELECT state FROM review_runs WHERE id=:r"), {"r": job.run_id}).scalar_one()
        stages = c.execute(text("SELECT state FROM stage_runs WHERE run_id=:r"), {"r": job.run_id}).fetchall()
    assert state == "failed", "an exhausted job must leave the queue, not be handed out again"
    assert run == "failed", "the run must not stay queued-looking while nothing runs it"
    assert all(s.state != "queued" for s in stages)


def test_a_registry_failure_fails_the_run_instead_of_escaping(env, monkeypatch, tmp_path):  # noqa: F811
    eng, job = _queued(env)

    class RegistryInvalid(Exception):
        """Stands in for the registry's own validation error; the pipeline must not let it escape."""

    def boom(_reg):  # type: ignore[no-untyped-def]
        raise RegistryInvalid("capability digest mismatch")

    monkeypatch.setattr(pipeline, "require_valid", boom)
    result = process_job(Attempt(
                                      engine=eng,
                                      job=job,
                                      store=LocalObjectStore(tmp_path),
                                      reg=load_registry(),
                                      limits=load_limits(),
                                      tool_root=Path("/tmp"),
                                      now=T0,
                                  ))
    assert result == "failed:internal_error"
    with eng.connect() as c:
        job_state = c.execute(text("SELECT state FROM jobs WHERE id=:id"), {"id": job.job_id}).scalar_one()
        run_state = c.execute(text("SELECT state FROM review_runs WHERE id=:r"), {"r": job.run_id}).scalar_one()
    assert job_state == "failed" and run_state == "failed"


def test_a_job_gets_the_three_attempts_the_cap_names(env):  # noqa: F811
    """Fails against `attempt >= max_attempts`: with `attempt` counting claims from 1, that refused the third claim, so
    a crashing job was executed twice while the cap and its comment said three times."""
    eng, job = _queued(env)
    with eng.begin() as c:  # two claims have been made, and the second worker died on it too
        c.execute(text("UPDATE jobs SET attempt=:a WHERE id=:id"), {"a": leases.MAX_ATTEMPTS - 1, "id": job.job_id})
    later = T0 + timedelta(seconds=5)
    with eng.begin() as c:
        third = leases.claim_next(c, "w2", later, 1)
    assert isinstance(third, leases.ClaimedJob), "the third claim must be handed out"
    assert third.attempt == leases.MAX_ATTEMPTS
    with eng.begin() as c:  # and the one after it is the attempt too many
        assert isinstance(leases.claim_next(c, "w3", later + timedelta(seconds=5), 1), leases.Exhausted)
