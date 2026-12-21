"""The queue and review bounds that were declared and never read now bind (ADR-016).

Pinned here: a review that has used its wall clock ends as `failed` with reason code
`review_wall_seconds_exceeded` before any analyzer runs and says so on the status route, the same check lets a review
inside its window through, the worker warns once about a job that waited past `queue_age_alert_seconds` and stays
quiet inside it, and the lease is renewed at a third of the shorter of the two bounds it is configured with.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, text
from tests.conftest import TOOL_ROOT
from tests.test_api_flow import NOW, env, setup_project, zip_bytes  # noqa: F401  (the shared PostgreSQL-backed API fixture)

from tracex.agents.models.providers import error_for
from tracex.agents.runtime import RunModel
from tracex.core.limits import load_limits
from tracex.core.model_contracts import GenerationRequest, GenerationResponse, Message, StaticFallback
from tracex.core.settings import Settings
from tracex.deterministic.catalog import load_registry
from tracex.engine.run import (
    Attempt,
    RunCancelled,
    WallClockExceeded,
    _bind_wall_clock,
    _require_within_wall_clock,
    process_job,
    tool_parallelism,
)
from tracex.engine.stages import failure_reason
from tracex.engine.stages import static as static_stage
from tracex.infrastructure.jobs import leases
from tracex.seam import SpecialistSeam, WallClock
from tracex.worker import main as worker_main
from tracex.worker.main import run_once

SECRET = "s" * 40


def _settings() -> Settings:
    # The analyzer root is only required by the worker's guard; a run stopped by its wall clock never reaches a tool.
    return Settings(session_secret=SecretStr(SECRET), analyzer_tool_root=TOOL_ROOT)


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


class _Budget:
    """The two ceilings the seam needs; the guard under test never reaches the budget itself."""

    call_limit = 10
    token_limit = 1000


def _request() -> GenerationRequest:
    return GenerationRequest(provider="fake", model="m", messages=(Message(role="user", content="review this"),))


def test_a_model_call_does_not_start_after_the_wall_clock_is_spent() -> None:
    """TX-031: the clock was checked between stages, and a model stage is many calls long.

    A stage that starts one second before the deadline dispatched every call it had planned: the bound stopped the
    review only after the last of them had been answered and charged. Now the dispatch itself asks, so a call that
    would begin after the deadline is never made.
    """
    calls: list[str] = []

    def dispatch(_run_id, _budget):
        async def generate(_request, _request_id, _cancelled=None):
            calls.append("sent")
            raise AssertionError("no call may be dispatched once the review's clock is spent")
        return generate

    seam = SpecialistSeam(dispatch, RunModel("fake", "m"), wall_clock=WallClock(lambda: -0.5))
    with pytest.raises(WallClockExceeded):
        asyncio.run(seam.generate_for(UUID(int=1), _Budget())(_request(), UUID(int=2)))
    assert calls == []


def test_a_call_the_wall_clock_ended_is_reported_as_the_bound_not_a_timeout() -> None:
    """The same call, one moment earlier: it went out, and the deadline is what ended it.

    A provider answering ``timeout`` after the review's own clock ran out used to be recorded as a slow provider, which
    is a different thing to look at: the model was not the problem, the review had no time left. The bound says so.
    """
    left = [0.05, 0.0]

    def dispatch(_run_id, _budget):
        async def generate(_request, _request_id, _cancelled=None):
            return GenerationResponse(provider="fake", model="m", status="error", duration_seconds=0.05,
                                      error=error_for("timeout"), model_calls=1,
                                      fallback=StaticFallback(reason="timeout", message=error_for("timeout").message,
                                                              model_calls=1, charged_tokens=0))
        return generate

    seam = SpecialistSeam(dispatch, RunModel("fake", "m"), wall_clock=WallClock(lambda: left.pop(0)))
    with pytest.raises(WallClockExceeded):
        asyncio.run(seam.generate_for(UUID(int=1), _Budget())(_request(), UUID(int=2)))
    # And the driver names it: the run is failed for the bound it hit, not for a provider that timed out.
    assert failure_reason(WallClockExceeded()) == "review_wall_seconds_exceeded"


def test_a_clock_that_cannot_answer_counts_as_spent() -> None:
    """The safe answer to "may I start more work?" is no: a fault in the clock must not buy the run more time."""
    clock = WallClock()
    clock.bind(lambda: 3.5)  # bound where the run's start is known
    assert clock.remaining() == 3.5

    def broken() -> float:
        raise RuntimeError("the clock is gone")

    clock.bind(broken)
    assert clock.remaining() == 0.0
    with pytest.raises(WallClockExceeded):
        seam_with(clock)


def seam_with(clock: WallClock) -> None:
    """Dispatch one call through a seam carrying ``clock``; raises whatever the guard raises."""
    async def generate(_request, _request_id, _cancelled=None):
        raise AssertionError("no call may be dispatched once the review's clock is spent")

    seam = SpecialistSeam(lambda _run_id, _budget: generate, RunModel("fake", "m"), wall_clock=clock)
    asyncio.run(seam.generate_for(UUID(int=1), _Budget())(_request(), UUID(int=2)))


def test_the_driver_binds_the_seam_clock_to_the_run_it_actually_has() -> None:
    """The seam is built before the pipeline knows when the run started, so the driver is what fills the clock in.

    A run with no start has no deadline, and nothing is bound: the clock keeps whatever it had, which is what the
    dispatch reads.
    """
    clock = WallClock(lambda: 99.0)
    seam = SpecialistSeam(lambda _run_id, _budget: None, RunModel("fake", "m"), wall_clock=clock)  # type: ignore[arg-type]
    deadline = NOW + timedelta(seconds=30)
    _bind_wall_clock(seam, deadline, lambda: NOW)
    assert clock.remaining() == 30.0
    _bind_wall_clock(seam, None, lambda: NOW)  # a run that never started keeps the bound it had
    assert clock.remaining() == 30.0
    _bind_wall_clock(None, deadline, lambda: NOW)  # a deterministic-only run has no seam to bind


def test_a_seam_with_no_clock_is_not_bounded() -> None:
    """A review with no start has no bound, and the dispatch must not invent one."""
    async def generate(_request, _request_id, _cancelled=None):
        return GenerationResponse(provider="fake", model="m", content="{}", status="completed", duration_seconds=0.0)

    seam = SpecialistSeam(lambda _run_id, _budget: generate, RunModel("fake", "m"))
    assert seam.wall_clock is None
    response = asyncio.run(seam.generate_for(UUID(int=1), _Budget())(_request(), UUID(int=2)))
    assert response.status == "completed"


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

    def spy(tool_ids: Any, run_one: Any, should_stop: Any, parallelism: int = 1) -> Any:
        seen.append(parallelism)
        raise RunCancelled()  # the cap is what is under test; the tools themselves are not run here

    monkeypatch.setattr(static_stage, "run_tools", spy)
    process_job(Attempt(
                             engine=eng,
                             job=job,
                             store=store,
                             reg=load_registry(),
                             limits=limits,
                             tool_root=TOOL_ROOT,
                             now=NOW,
                             parallelism=limits.analyzer_tasks_per_review + 7,
                         ))
    assert seen == [limits.analyzer_tasks_per_review]
