"""F2: liveness and readiness, request-id propagation, percentiles, and the two queue alerts."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from tests.helpers import make_world

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.infrastructure.observability import health, metrics


def test_percentiles_are_nearest_rank_over_the_window() -> None:
    metrics.reset()
    for v in range(1, 101):
        metrics.observe("stage_seconds", float(v), stage="scan")
    assert metrics.percentile("stage_seconds", 50, stage="scan") == 50.0
    assert metrics.percentile("stage_seconds", 95, stage="scan") == 95.0
    snap = metrics.snapshot()
    assert snap['stage_seconds_p95{stage="scan"}'] == 95.0
    assert snap['stage_seconds_count{stage="scan"}'] == 100.0
    assert metrics.percentile("absent", 50) is None
    metrics.reset()


def test_the_sample_window_is_bounded() -> None:
    metrics.reset()
    for v in range(metrics.SAMPLE_WINDOW + 500):
        metrics.observe("w_seconds", float(v))
    assert metrics.percentile("w_seconds", 100) == float(metrics.SAMPLE_WINDOW + 499)
    assert metrics.percentile("w_seconds", 1) >= 500.0  # the oldest 500 fell out of the window
    metrics.reset()


@pytest.mark.parametrize("labels", [{"run_id": "x"}, {"prompt": "x"}, {"stage": "has space"}])
def test_observe_refuses_the_labels_inc_refuses(labels: dict[str, str]) -> None:
    with pytest.raises(ValueError):
        metrics.observe("m_seconds", 1.0, **labels)


def test_liveness_never_touches_the_database() -> None:
    assert health.liveness() == {"status": "ok"}


def test_readiness_is_not_ready_and_says_why_when_the_database_is_unreachable() -> None:
    """TX-039: readiness answers a reason rather than False, so a probe can say what is wrong.

    The reason is what the health route reports, and it names the failure without quoting the driver's own text.
    """
    from sqlalchemy import create_engine
    dead = create_engine("postgresql+psycopg://u:p@127.0.0.1:1/none", connect_args={"connect_timeout": 1})
    reason = health.readiness(dead)
    assert reason, "an unreachable database is not ready"
    assert "database" in reason.lower()
    assert reason == "the database did not answer: OperationalError"


NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


def _make_job(engine, state: str, created_ago: int, heartbeat_ago: int | None) -> None:  # type: ignore[no-untyped-def]
    w = make_world(engine)
    hb = None if heartbeat_ago is None else NOW - timedelta(seconds=heartbeat_ago)
    with engine.begin() as c:
        c.execute(text("INSERT INTO jobs(project_id,run_id,idempotency_key,state,created_at,heartbeat_at,lease_until) "
                       "VALUES (:p,:r,'k-1',:s,:c,:h,:u)"),
                  {"p": w["project_id"], "r": w["run_id"], "s": state, "c": NOW - timedelta(seconds=created_ago), "h": hb,
                   "u": NOW + timedelta(seconds=30) if state == "leased" else None})


def _alerts(engine):  # type: ignore[no-untyped-def]
    with engine.connect() as c:
        return {a.name: a for a in health.queue_alerts(c, NOW, load_limits())}


def test_no_jobs_no_alerts(engine) -> None:  # type: ignore[no-untyped-def]
    assert _alerts(engine) == {}


def test_a_queued_job_older_than_five_minutes_fires_queue_age(engine) -> None:  # type: ignore[no-untyped-def]
    limit = load_limits().queue_age_alert_seconds
    assert limit == 300
    _make_job(engine, "queued", created_ago=limit + 1, heartbeat_ago=None)
    a = _alerts(engine)
    assert set(a) == {"queue_age"} and a["queue_age"].value_seconds == limit + 1


def test_a_queued_job_at_the_threshold_does_not_fire(engine) -> None:  # type: ignore[no-untyped-def]
    _make_job(engine, "queued", created_ago=load_limits().queue_age_alert_seconds, heartbeat_ago=None)
    assert _alerts(engine) == {}


def test_a_leased_job_with_an_old_heartbeat_fires_worker_heartbeat(engine) -> None:  # type: ignore[no-untyped-def]
    limit = load_limits().heartbeat_stale_seconds
    assert limit == 60
    _make_job(engine, "leased", created_ago=10, heartbeat_ago=limit + 1)
    assert set(_alerts(engine)) == {"worker_heartbeat"}


def test_a_leased_job_with_a_fresh_heartbeat_is_clear(engine) -> None:  # type: ignore[no-untyped-def]
    _make_job(engine, "leased", created_ago=10, heartbeat_ago=5)
    assert _alerts(engine) == {}


def test_finished_jobs_never_alert(engine) -> None:  # type: ignore[no-untyped-def]
    _make_job(engine, "succeeded", created_ago=99999, heartbeat_ago=99999)
    assert _alerts(engine) == {}


@pytest.fixture()
def client(engine, tmp_path):  # type: ignore[no-untyped-def]
    settings = Settings(session_secret=SecretStr("x" * 40), allowed_origins=["https://localhost"],
                        secret_store_dir=tmp_path / "sec", object_store_dir=tmp_path / "obj")
    return TestClient(create_app(engine, settings, load_limits(), clock=lambda: NOW))


def test_live_and_ready_answer_without_a_session(client) -> None:  # type: ignore[no-untyped-def]
    assert client.get("/v1/health").json() == {"status": "ok"}
    assert client.get("/v1/health/live").json() == {"status": "ok"}
    r = client.get("/v1/health/ready")
    assert r.status_code == 200 and r.json() == {"status": "ready"}


def test_ready_is_503_when_the_database_is_gone(tmp_path) -> None:  # type: ignore[no-untyped-def]
    dead = create_engine("postgresql+psycopg://u:p@127.0.0.1:1/none", connect_args={"connect_timeout": 1})
    settings = Settings(session_secret=SecretStr("x" * 40), secret_store_dir=tmp_path / "s", object_store_dir=tmp_path / "o")
    c = TestClient(create_app(dead, settings, load_limits()))
    assert c.get("/v1/health/live").status_code == 200  # a database outage must not look like a dead process
    assert c.get("/v1/health/ready").status_code == 503


def test_a_well_formed_incoming_request_id_is_kept(client) -> None:  # type: ignore[no-untyped-def]
    r = client.get("/v1/health", headers={"X-Request-Id": "edge-0123456789abcdef"})
    assert r.headers["X-Request-Id"] == "edge-0123456789abcdef"


@pytest.mark.parametrize("bad", ["short", "has space in it 123456", "x" * 65, "a\u00e9" * 6])
def test_a_malformed_incoming_request_id_is_replaced(client, bad: str) -> None:  # type: ignore[no-untyped-def]
    try:
        r = client.get("/v1/health", headers={"X-Request-Id": bad})
    except UnicodeEncodeError:
        return  # a header that cannot be sent is not a case the server sees
    assert r.headers["X-Request-Id"] != bad and len(r.headers["X-Request-Id"]) == 32


def test_requests_are_timed_per_method_and_status_class(client) -> None:  # type: ignore[no-untyped-def]
    metrics.reset()
    client.get("/v1/health")
    client.get("/v1/projects")  # 401
    snap = metrics.snapshot()
    assert snap['http_request_seconds_count{method="GET",status_class="2xx"}'] == 1.0
    assert snap['http_request_seconds_count{method="GET",status_class="4xx"}'] == 1.0
    assert 'http_request_seconds_p95{method="GET",status_class="2xx"}' in snap
    assert not any("projects" in k for k in snap)  # no path label: no high-cardinality or private labels
    metrics.reset()
