"""The tool cache is on unless the deployment turns it off (ADR-038)."""

from __future__ import annotations

import pytest

from tracex.core.settings import Settings
from tracex.modules.reviews.pipeline import Attempt

SECRET = "x" * 40


def test_the_cache_is_on_when_nothing_is_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRACEX_TOOL_CACHE_ENABLED", raising=False)
    assert Settings(session_secret=SECRET).tool_cache_enabled is True


@pytest.mark.parametrize("value", ["false", "0"])
def test_the_variable_turns_it_off(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("TRACEX_TOOL_CACHE_ENABLED", value)
    assert Settings(session_secret=SECRET).tool_cache_enabled is False


def test_a_bare_attempt_still_runs_cold() -> None:
    """The library default is unchanged: only the worker, which passes the setting, caches."""
    assert Attempt.__dataclass_fields__["tool_cache"].default is False


def _attempt_the_worker_builds(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> Attempt:
    """Run the worker's run_once up to the pipeline, with no database, and return the Attempt it hands over."""
    import uuid
    from contextlib import contextmanager
    from datetime import UTC, datetime
    from types import SimpleNamespace
    from typing import Any

    from tracex.infrastructure.jobs import leases
    from tracex.worker import main as worker

    now = datetime(2026, 1, 1, tzinfo=UTC)
    job = leases.ClaimedJob(job_id=uuid.uuid4(), project_id=uuid.uuid4(), run_id=uuid.uuid4(), generation=1, attempt=1,
                            queued_at=now)

    @contextmanager
    def begin() -> Any:
        yield SimpleNamespace()

    seen: list[Attempt] = []
    monkeypatch.setattr(worker.leases, "claim_next", lambda *_a, **_k: job)
    monkeypatch.setattr(worker, "keep_the_lease", lambda *_a, **_k: None)
    monkeypatch.setattr(worker, "load_registry", lambda: SimpleNamespace())
    monkeypatch.setattr(worker.pipeline, "process_job", lambda attempt: seen.append(attempt) or "done")
    limits = SimpleNamespace(lease_seconds=60, heartbeat_stale_seconds=60, queue_age_alert_seconds=10_000)
    worker.run_once(SimpleNamespace(begin=begin), settings, limits, SimpleNamespace(), "w", now=lambda: now)  # type: ignore[arg-type]
    assert len(seen) == 1
    return seen[0]


@pytest.mark.parametrize("enabled", [True, False])
def test_the_worker_hands_the_setting_to_the_attempt(monkeypatch: pytest.MonkeyPatch, enabled: bool) -> None:
    """worker/main.py passes settings.tool_cache_enabled, so the default turned on in Settings reaches the pipeline."""
    from pathlib import Path

    settings = Settings(session_secret=SECRET, analyzer_tool_root=Path("/tools"), tool_cache_enabled=enabled)
    assert _attempt_the_worker_builds(monkeypatch, settings).tool_cache is enabled


def test_a_worker_on_the_default_settings_runs_with_the_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    from pathlib import Path

    monkeypatch.delenv("TRACEX_TOOL_CACHE_ENABLED", raising=False)
    settings = Settings(session_secret=SECRET, analyzer_tool_root=Path("/tools"))
    assert _attempt_the_worker_builds(monkeypatch, settings).tool_cache is True
