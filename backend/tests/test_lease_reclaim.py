"""A short lease must not let a second worker run a job that is still in flight."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from tests.test_api_flow import env, setup_project, zip_bytes  # noqa: F401

from tracex.infrastructure.jobs import leases

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def _queued(env) -> object:  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    r = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers={**h, "Idempotency-Key": "lease-race-1"})
    assert r.status_code == 202
    return eng


def test_an_expired_lease_is_reclaimed(env):  # noqa: F811
    eng = _queued(env)
    with eng.begin() as c:
        first = leases.claim_next(c, "w1", T0, 1)
    assert first is not None
    with eng.begin() as c:  # still inside the lease
        assert leases.claim_next(c, "w2", T0 + timedelta(milliseconds=500), 1) is None
    with eng.begin() as c:  # lease expired: a second worker takes it over, with a new generation
        second = leases.claim_next(c, "w2", T0 + timedelta(seconds=2), 1)
    assert second is not None and second.job_id == first.job_id and second.generation > first.generation
    with eng.begin() as c:  # the first worker is now fenced off
        try:
            leases.heartbeat(c, first, T0 + timedelta(seconds=3), 1)
            raise AssertionError("the stale worker was allowed to heartbeat")
        except leases.StaleLease:
            pass


def test_the_heartbeat_keeps_the_job_away_from_a_second_worker(env):  # noqa: F811
    eng = _queued(env)
    with eng.begin() as c:
        mine = leases.claim_next(c, "w1", T0, 2)
    assert mine is not None
    with eng.begin() as c:  # renew before it expires, the way tracex.worker.main does
        leases.heartbeat(c, mine, T0 + timedelta(seconds=1), 2)
    with eng.begin() as c:  # the original expiry has passed, the renewed one has not
        assert leases.claim_next(c, "w2", T0 + timedelta(seconds=2), 2) is None
    with eng.begin() as c:
        leases.heartbeat(c, mine, T0 + timedelta(seconds=2), 2)  # still the owner
