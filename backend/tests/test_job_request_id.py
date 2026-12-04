"""The API request id is stored on the job it creates and handed to the worker (F2 follow-up, migration 0021)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from tests.test_api_flow import env, setup_project, zip_bytes  # noqa: F401  (env is a fixture)

from tracex.core.limits import load_limits
from tracex.infrastructure.jobs import leases
from tracex.infrastructure.observability import health


def _scan(cl, h, pid, aid, key, rid=None):
    headers = {**h, "Idempotency-Key": key, **({"X-Request-Id": rid} if rid else {})}
    return cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers=headers)


def test_the_request_id_of_the_scan_request_is_on_the_job_and_reaches_the_worker(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    r = _scan(cl, h, pid, aid, "key-job-rid-1", rid="api-req-0123456789")
    assert r.status_code == 202 and r.headers["X-Request-Id"] == "api-req-0123456789"
    with eng.begin() as c:
        assert c.execute(text("SELECT request_id FROM jobs")).scalar_one() == "api-req-0123456789"
        job = leases.claim_next(c, "w1", datetime.now(UTC), 60)
    assert isinstance(job, leases.ClaimedJob) and job.origin_request_id == "api-req-0123456789"


def test_a_request_without_an_id_still_gets_the_one_the_api_made(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    r = _scan(cl, h, pid, aid, "key-job-rid-2")
    with eng.connect() as c:
        stored = c.execute(text("SELECT request_id FROM jobs")).scalar_one()
    assert stored == r.headers["X-Request-Id"] and stored not in ("", "-")


def test_a_job_with_no_request_id_is_claimable_and_the_alert_names_the_request_when_there_is_one(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    _scan(cl, h, pid, aid, "key-job-rid-3", rid="api-req-alert-0001")
    limits = load_limits()
    late = datetime.now(UTC) + timedelta(seconds=limits.queue_age_alert_seconds + 60)
    with eng.connect() as c:
        alerts = health.queue_alerts(c, late, limits)
    assert [a.name for a in alerts] == ["queue_age"] and "api-req-alert-0001" in alerts[0].detail
    with eng.begin() as c:
        c.execute(text("UPDATE jobs SET request_id = NULL"))
        assert "created by request" not in health.queue_alerts(c, late, limits)[0].detail
        job = leases.claim_next(c, "w1", datetime.now(UTC), 60)
    assert job.origin_request_id is None
