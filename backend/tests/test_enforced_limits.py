"""The queue and review bounds that were declared and never read now bind (ADR-016).

Pinned here: a review that has used its wall clock ends as `failed` with reason code
`review_wall_seconds_exceeded` before any analyzer runs and says so on the status route, the same check lets a review
inside its window through, the worker warns once about a job that waited past `queue_age_alert_seconds` and stays
quiet inside it, and the lease is renewed at a third of the shorter of the two bounds it is configured with.
"""
from __future__ import annotations

import logging
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, text
from tests.test_api_flow import NOW, env, setup_project, zip_bytes  # noqa: F401  (the shared PostgreSQL-backed API fixture)

from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.deterministic.catalog import load_registry
from tracex.engine.run import Attempt, RunCancelled, WallClockExceeded, _require_within_wall_clock, process_job, tool_parallelism
from tracex.engine.stages import static as static_stage
from tracex.infrastructure.jobs import leases
from tracex.worker import main as worker_main
from tracex.worker.main import run_once

SECRET = "s" * 40


def _settings() -> Settings:
    # The analyzer root is only required by the worker's guard; a run stopped by its wall clock never reaches a tool.
    return Settings(session_secret=SecretStr(SECRET), analyzer_tool_root=Path("/tmp/sg"))


def _queued_scan(engine: Engine, login: Any, *, started_seconds_ago: int | None, queued_seconds_ago: int = 0,
                 key: str = "limits-0001") -> tuple[Any, str, str]:
    """One project with one scan queued, its run started (or not) and its job queued a while ago."""
    client, headers = login("a")
    pid, aid, _, _ = setup_project(client, headers, zip_bytes({"a.js": b"1"}))
    sid = client.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid},
                      headers={**headers, "Idempotency-Key": key}).json()["scan_id"]
    with engine.begin() as c:
        run_id = c.execute(text("SELECT id FROM review_runs WHERE project_id=:p"), {"p": pid}).scalar_one()
        if started_seconds_ago is not None:
            c.execute(text("UPDATE review_runs SET started_at=:s WHERE id=:r"),
                      {"s": NOW - timedelta(seconds=started_seconds_ago), "r": run_id})
        if queued_seconds_ago:
            c.execute(text("UPDATE jobs SET created_at=:q WHERE run_id=:r"),
                      {"q": NOW - timedelta(seconds=queued_seconds_ago), "r": run_id})
    return client, str(pid), str(sid)


def test_a_review_past_its_wall_clock_fails_with_its_own_reason(env, monkeypatch) -> None:  # noqa: F811
    limits = load_limits()
    eng, store, login = env
    client, pid, sid = _queued_scan(eng, login, started_seconds_ago=limits.review_wall_seconds + 100)

    def no_tool(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("an analyzer ran in a review whose wall clock was already spent")

    monkeypatch.setattr(static_stage, "run_registered_tool", no_tool)
    assert run_once(eng, _settings(), limits, store, "w1", lambda: NOW) == "failed:review_wall_seconds_exceeded"

    body = client.get(f"/v1/projects/{pid}/scans/{sid}/status").json()
    assert body["state"] == "failed"
    assert body["failure"]["code"] == "review_wall_seconds_exceeded"


def test_a_review_inside_its_wall_clock_is_not_stopped_by_the_bound(env) -> None:  # noqa: F811
    limits = load_limits()
    eng, store, login = env
    _client, _pid, _sid = _queued_scan(eng, login, started_seconds_ago=limits.review_wall_seconds - 100)
    # The analyzer may or may not exist in this environment, so the run can fail for another reason. What must not
    # happen is the wall-clock reason, which would mean the bound fires on a review that still has time left.
    assert run_once(eng, _settings(), limits, store, "w1", lambda: NOW) != "failed:review_wall_seconds_exceeded"


def test_a_queued_job_past_the_alert_threshold_is_logged_once(env, caplog) -> None:  # noqa: F811
    limits = load_limits()
    eng, store, login = env
    _queued_scan(eng, login, started_seconds_ago=limits.review_wall_seconds + 100,
                 queued_seconds_ago=limits.queue_age_alert_seconds + 600)
    with caplog.at_level(logging.WARNING, logger="tracex.worker"):
        run_once(eng, _settings(), limits, store, "w1", lambda: NOW)
    waited = [record for record in caplog.records if "waited" in record.getMessage()]
    assert len(waited) == 1
    message = waited[0].getMessage()
    assert f"{limits.queue_age_alert_seconds}s" in message and "alert threshold" in message


def test_a_job_inside_the_queue_threshold_logs_no_alert(env, caplog) -> None:  # noqa: F811
    limits = load_limits()
    eng, store, login = env
    _queued_scan(eng, login, started_seconds_ago=limits.review_wall_seconds + 100,
                 queued_seconds_ago=limits.queue_age_alert_seconds - 60, key="limits-0002")
    with caplog.at_level(logging.WARNING, logger="tracex.worker"):
        run_once(eng, _settings(), limits, store, "w1", lambda: NOW)
    assert [record for record in caplog.records if "waited" in record.getMessage()] == []


def test_the_lease_is_renewed_at_a_third_of_the_shorter_bound() -> None:
    assert leases.renewal_interval(60, 60) == 20.0
    assert leases.renewal_interval(300, 60) == 20.0  # a long lease cannot stretch the heartbeat past its own bound
    assert leases.renewal_interval(6, 600) == 2.0
    assert leases.renewal_interval(1, 1) == 1.0  # never a busy loop


def test_the_worker_passes_both_bounds_to_the_renewal_interval(env, monkeypatch) -> None:  # noqa: F811
    limits = load_limits()
    eng, store, login = env
    _queued_scan(eng, login, started_seconds_ago=limits.review_wall_seconds + 100, key="limits-0003")
    seen: list[tuple[int, int]] = []

    def recorder(lease_seconds: int, heartbeat_stale_seconds: int) -> float:
        seen.append((lease_seconds, heartbeat_stale_seconds))
        return 1.0

    monkeypatch.setattr(worker_main.leases, "renewal_interval", recorder)
    run_once(eng, _settings(), limits, store, "w1", lambda: NOW)
    assert seen == [(limits.lease_seconds, limits.heartbeat_stale_seconds)]


def test_the_bound_is_read_from_the_run_start_and_a_missing_one_is_no_bound() -> None:
    clock = lambda: NOW  # noqa: E731
    _require_within_wall_clock(None, clock)  # a run that never started has no clock to run out of
    _require_within_wall_clock(NOW + timedelta(seconds=1), clock)  # still inside
    with pytest.raises(WallClockExceeded):
        _require_within_wall_clock(NOW - timedelta(seconds=1), clock)


# ---------- analyzer_tasks_per_review ----------


def test_the_tool_parallelism_is_capped_by_the_review_limit() -> None:
    """A caller may ask for fewer tools at once, never more than ADR-016 allows."""
    limits = load_limits()
    assert tool_parallelism(1, limits) == 1
    assert tool_parallelism(limits.analyzer_tasks_per_review, limits) == limits.analyzer_tasks_per_review
    assert tool_parallelism(limits.analyzer_tasks_per_review + 7, limits) == limits.analyzer_tasks_per_review
    assert tool_parallelism(10_000, limits) == limits.analyzer_tasks_per_review
    assert tool_parallelism(0, limits) == 1  # never zero workers: one tool still has to run


def test_a_run_asking_for_more_parallelism_runs_at_the_limit(env, monkeypatch) -> None:  # noqa: F811
    limits = load_limits()
    eng, store, login = env
    _queued_scan(eng, login, started_seconds_ago=None, key="limits-par")
    with eng.begin() as c:
        job = leases.claim_next(c, "w1", NOW, 60)
    seen: list[int] = []

    def spy(tool_ids: Any, run_one: Any, stop_requested: Any, parallelism: int = 1) -> Any:
        seen.append(parallelism)
        raise RunCancelled()  # the cap is what is under test; the tools themselves are not run here

    monkeypatch.setattr(static_stage, "run_tools", spy)
    process_job(Attempt(
                             engine=eng,
                             job=job,
                             store=store,
                             reg=load_registry(),
                             limits=limits,
                             tool_root=Path("/tmp/sg"),
                             now=NOW,
                             parallelism=limits.analyzer_tasks_per_review + 7,
                         ))
    assert seen == [limits.analyzer_tasks_per_review]
