"""`start` fills a run that has not ended, and does nothing to one that has (ERR-35).

The module's first rule says a run that has ended is never rewritten and that `start` only fills a run that has not
ended. The statement carried no such condition, so the invariant held by the caller's cancellation check and by the
`terminal_has_end` CHECK aborting the transaction, which is a failure rather than the no-op the rule promises.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from helpers import make_world
from tracex.modules.reviews import runs

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _run(engine, world):  # type: ignore[no-untyped-def]
    with engine.begin() as c:
        return c.execute(text("SELECT state, started_at, ended_at FROM review_runs WHERE id=:r"),
                         {"r": world["run_id"]}).one()


def test_a_live_run_is_started(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine)
    with engine.begin() as c:
        runs.start(c, world["run_id"], NOW)
    row = _run(engine, world)
    assert row.state == "running" and row.started_at == NOW and row.ended_at is None


def test_a_run_that_has_ended_is_left_exactly_as_it_was(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine)
    ended = NOW + timedelta(minutes=5)
    with engine.begin() as c:
        runs.start(c, world["run_id"], NOW)
        runs.finish(c, world["run_id"], "completed", ended)
    with engine.begin() as c:
        runs.start(c, world["run_id"], ended + timedelta(minutes=5))
    row = _run(engine, world)
    assert row.state == "completed"
    assert row.started_at == NOW and row.ended_at == ended
