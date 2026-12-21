"""D3/D4/D5: the worker is wired to the seam, and the seam it builds is the run's own.

The seam module is tested against a real dispatch; this is the wire above it. It is pinned here because the gap the
R1 handover found was exactly a missing wire: every piece worked and the worker passed ``specialists=None``, so a
real scan never sent a request. A later change that drops the factory, or hands the pipeline a seam built for another
run, fails these tests rather than quietly returning every scan to deterministic-only.
"""

from __future__ import annotations

import datetime as dt
import json
import uuid
from pathlib import Path
from unittest.mock import Mock

import pytest
from sqlalchemy import Engine, text
from tests.conftest import TOOL_ROOT

from helpers import make_world
from tracex.bootstrap import model_seam as seam_module
from tracex.core.limits import load_limits
from tracex.core.model_contracts import ModelProfile
from tracex.core.settings import Settings
from tracex.engine.run import Attempt
from tracex.infrastructure.jobs import leases
from tracex.infrastructure.storage.objects import LocalObjectStore
from tracex.worker import main as worker_main

LIMITS = load_limits()


class _Gateway:
    """Enough of a gateway to build a seam with: nothing here dispatches."""


def _connection(engine: Engine, account_id, provider: str = "openai") -> uuid.UUID:
    with engine.begin() as c:
        return c.execute(
            text("INSERT INTO model_connections(account_id,provider,secret_ref,status,verified_at) "
                 "VALUES (:a,:p,'secret://k','ready',now()) RETURNING id"),
            {"a": account_id, "p": provider},
        ).scalar_one()


def _pin(engine: Engine, run_id, connection_id) -> None:
    """Pin the connection and the model the caller chose for it: a run with no chosen model gets no seam (TX-006)."""
    chosen = json.dumps({"id": "chosen-model",
                         "profile": ModelProfile(max_output_tokens=1024, timeout_seconds=21).model_dump(mode="json")})
    with engine.begin() as c:
        c.execute(text("UPDATE review_runs SET model_connection_id=:c, selected_model=CAST(:m AS jsonb) WHERE id=:r"),
                  {"c": connection_id, "r": run_id, "m": chosen})


def _job(engine: Engine) -> leases.ClaimedJob:
    with engine.begin() as c:
        claimed = leases.claim_next(c, "w1", dt.datetime(2026, 1, 1, tzinfo=dt.UTC), 60)
    assert isinstance(claimed, leases.ClaimedJob)
    return claimed


def test_the_worker_builds_a_seam_for_the_connection_the_run_pinned(engine: Engine) -> None:
    world = make_world(engine, with_job=True)
    _pin(engine, world["run_id"], _connection(engine, world["account_id"], "anthropic"))
    factory = worker_main.SeamFactory(engine, _Gateway())  # type: ignore[arg-type]
    seam = factory(_job(engine))
    assert seam is not None
    assert seam.model.provider == "anthropic"
    # the account has not turned code sharing on, so the seam sends no source (D7)
    assert seam.share_code is False


def test_the_seam_reads_the_code_sharing_setting_at_dispatch_time(engine: Engine) -> None:
    """A setting turned off between the scan and the call is honoured: it is read per run, never remembered on the run."""
    world = make_world(engine, with_job=True)
    _pin(engine, world["run_id"], _connection(engine, world["account_id"]))
    with engine.begin() as c:
        c.execute(text("UPDATE accounts SET share_code_with_models=true WHERE id=:a"), {"a": world["account_id"]})
    seam = worker_main.SeamFactory(engine, _Gateway())(_job(engine))  # type: ignore[arg-type]
    assert seam is not None and seam.share_code is True


def test_the_seam_follows_the_account_setting_after_it_was_built(engine: Engine) -> None:
    """Off means off for the tasks that have not started: the seam asks the account row each time, not once at build."""
    world = make_world(engine, with_job=True)
    _pin(engine, world["run_id"], _connection(engine, world["account_id"]))

    def set_sharing(value: bool) -> None:
        with engine.begin() as c:
            c.execute(text("UPDATE accounts SET share_code_with_models=:v WHERE id=:a"),
                      {"v": value, "a": world["account_id"]})

    set_sharing(True)
    seam = worker_main.SeamFactory(engine, _Gateway())(_job(engine))  # type: ignore[arg-type]
    assert seam is not None and seam.sharing_now() is True
    set_sharing(False)
    assert seam.sharing_now() is False  # built while on, answers off once the account turns it off
    set_sharing(True)
    assert seam.sharing_now() is True


def test_a_run_that_pinned_no_connection_gets_no_seam(engine: Engine) -> None:
    """The deterministic-only scan, which is what every scan was before this wire existed, stays one."""
    make_world(engine, with_job=True)
    factory = worker_main.SeamFactory(engine, _Gateway())  # type: ignore[arg-type]
    assert factory(_job(engine)) is None


def test_run_once_hands_the_factory_to_the_pipeline(engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The wire under test: a claimed job is processed with the factory, not with a seam and not with nothing."""
    make_world(engine, with_job=True)
    seen: dict[str, object] = {}

    def capture(attempt: Attempt) -> str:
        # What the pipeline is handed, read off the attempt: the two seams are what this pins, not how they travel.
        seen.update({"seam_for": attempt.seam_for, "specialists": attempt.specialists})
        return "completed"

    # The worker imported process_job by name, so the binding to replace is the one in the worker's namespace.
    monkeypatch.setattr(worker_main, "process_job", capture)
    factory = Mock(name="seam_for")
    settings = Settings(session_secret="s" * 40, analyzer_tool_root=TOOL_ROOT)
    state = worker_main.run_once(engine, settings, LIMITS, LocalObjectStore(tmp_path / "obj"), "w1",
                                 lambda: dt.datetime(2026, 1, 1, tzinfo=dt.UTC), seam_for=factory)
    assert state == "completed"
    assert seen["seam_for"] is factory
    assert seen["specialists"] is None  # the factory is the only way model work reaches the pipeline


def test_a_settings_read_that_fails_starts_the_run_with_sharing_off(engine: Engine, monkeypatch) -> None:
    """A run does not fail over a setting that can be read again in a moment, and source goes nowhere meanwhile.

    The account has sharing on, so a read that worked would start the seam with it on: what this pins is that the
    failure is absorbed into the safe answer rather than into an exception out of run creation.
    """
    world = make_world(engine, with_job=True)
    _pin(engine, world["run_id"], _connection(engine, world["account_id"]))
    with engine.begin() as c:
        c.execute(text("UPDATE accounts SET share_code_with_models=true WHERE id=:a"), {"a": world["account_id"]})

    def broken(*_args, **_kwargs):
        raise RuntimeError("the account row could not be read")

    monkeypatch.setattr(seam_module, "share_code_for_run", broken)
    seam = worker_main.SeamFactory(engine, _Gateway())(_job(engine))
    assert seam is not None
    assert seam.share_code is False
    assert seam.sharing_now() is False
