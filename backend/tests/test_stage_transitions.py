"""A stage moves only where the transition table allows, and a finished stage keeps its own ending.

The two writers of ``stage_runs`` are in different processes: the API queues and cancels, the worker moves and closes.
Before the table, a move the row did not allow was a silent no-op, so a caller that had lost track of a run looked
exactly like one that had succeeded. These tests hold the rule and the refusal.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import text
from tests.test_worker_attempts import T0, _queued, env  # noqa: F401

from tracex.engine.run import _close_open_stages
from tracex.engine import state as stage_state


def _row(eng, job, stage_id: str):  # type: ignore[no-untyped-def]
    with eng.begin() as c:  # type: ignore[union-attr]
        return c.execute(
            text("SELECT state, reason, started_at, ended_at FROM stage_runs "
                 "WHERE project_id=:p AND run_id=:r AND stage_id=:g"),
            {"p": job.project_id, "r": job.run_id, "g": stage_id}).one()


def _move(eng, job, stage_id: str, state: str, at=None, reason: str | None = None) -> None:  # type: ignore[no-untyped-def]
    with eng.begin() as c:  # type: ignore[union-attr]
        stage_state.move(c, job.project_id, job.run_id, stage_id, state, at or T0, reason)


def test_the_table_covers_every_persisted_state() -> None:
    """A state with no row in the table would be a state nothing can move into or out of, silently."""
    assert set(stage_state.STAGE_TRANSITIONS) == set(stage_state.STAGE_STATES)
    for targets in stage_state.STAGE_TRANSITIONS.values():
        assert targets <= set(stage_state.STAGE_STATES)
    for state in stage_state.TERMINAL_STAGE_STATES:
        assert stage_state.STAGE_TRANSITIONS[state] == frozenset(), state


def test_a_stage_runs_and_then_ends(env) -> None:  # noqa: F811
    eng, job = _queued(env)
    _move(eng, job, "ingest", "running")
    assert _row(eng, job, "ingest").state == "running"
    assert _row(eng, job, "ingest").started_at is not None
    _move(eng, job, "ingest", "completed", T0 + timedelta(seconds=5))
    row = _row(eng, job, "ingest")
    assert row.state == "completed"
    assert row.ended_at is not None


def test_a_running_stage_cannot_go_back_to_queued(env) -> None:  # noqa: F811
    eng, job = _queued(env)
    _move(eng, job, "ingest", "running")
    with pytest.raises(stage_state.IllegalTransition):
        _move(eng, job, "ingest", "queued")
    assert _row(eng, job, "ingest").state == "running"


def test_a_queued_stage_ends_in_the_commit_that_writes_it(env) -> None:  # noqa: F811
    """The report stage is written in the transaction that publishes it, so it ends without a running interval.

    That is the one move from `queued` straight to a terminal state the table allows, and it stays allowed because
    giving the stage a running interval would change what the status view shows for a finished scan.
    """
    eng, job = _queued(env)
    _move(eng, job, "report", "completed", T0 + timedelta(seconds=5))
    row = _row(eng, job, "report")
    assert row.state == "completed"
    # Both ends land on the instant it was written: there is no interval in which the stage was running.
    assert row.started_at == row.ended_at


def test_a_finished_stage_keeps_its_own_ending(env) -> None:  # noqa: F811
    """A retry that ends the same stage again is safe; a different ending is refused."""
    eng, job = _queued(env)
    _move(eng, job, "ingest", "running")
    _move(eng, job, "ingest", "completed", T0 + timedelta(seconds=5), "static_checks_failed")
    first = _row(eng, job, "ingest")

    _move(eng, job, "ingest", "completed", T0 + timedelta(seconds=60), "something_else")
    again = _row(eng, job, "ingest")
    assert again.ended_at == first.ended_at
    assert again.reason == "static_checks_failed"

    with pytest.raises(stage_state.IllegalTransition):
        _move(eng, job, "ingest", "failed", T0 + timedelta(seconds=90), "too_late")
    assert _row(eng, job, "ingest").state == "completed"


def test_a_resumed_attempt_re_enters_a_finished_stage_without_rewriting_it(env) -> None:  # noqa: F811
    """A second attempt walks the same stages; the ones a previous attempt committed keep their ending."""
    eng, job = _queued(env)
    _move(eng, job, "ingest", "running")
    _move(eng, job, "ingest", "completed", T0 + timedelta(seconds=5))
    first = _row(eng, job, "ingest")
    _move(eng, job, "ingest", "running", T0 + timedelta(seconds=60))
    assert _row(eng, job, "ingest") == first


def test_an_unknown_state_or_stage_is_refused(env) -> None:  # noqa: F811
    eng, job = _queued(env)
    with pytest.raises(stage_state.IllegalTransition):
        _move(eng, job, "ingest", "finished")
    with pytest.raises(stage_state.IllegalTransition):
        _move(eng, job, "no_such_stage", "running")


def test_skip_open_closes_only_what_is_still_open(env) -> None:  # noqa: F811
    """The backstop after a failure must not rewrite the stages that already did their work."""
    eng, job = _queued(env)
    _move(eng, job, "ingest", "running")
    _move(eng, job, "ingest", "completed", T0 + timedelta(seconds=5))
    _move(eng, job, "static_analysis", "running")
    with eng.begin() as c:  # type: ignore[union-attr]
        stage_state.skip_open(c, job.project_id, job.run_id, T0 + timedelta(seconds=9), "upstream_failed")
    assert _row(eng, job, "ingest").state == "completed"
    assert _row(eng, job, "static_analysis").state == "skipped"
    assert _row(eng, job, "report").state == "skipped"
    assert _row(eng, job, "report").reason == "upstream_failed"


def test_cancelling_a_run_cancels_only_what_is_still_open(env) -> None:  # noqa: F811
    eng, job = _queued(env)
    _move(eng, job, "ingest", "running")
    _move(eng, job, "ingest", "completed", T0 + timedelta(seconds=5))
    with eng.begin() as c:  # type: ignore[union-attr]
        stage_state.cancel_open(c, job.project_id, job.run_id, T0 + timedelta(seconds=9))
    assert _row(eng, job, "ingest").state == "completed"
    assert _row(eng, job, "static_analysis").state == "cancelled"


_ALLOWED_EDGES = sorted((was, now) for was, targets in stage_state.STAGE_TRANSITIONS.items() for now in targets)


@pytest.mark.parametrize(("was", "now"), _ALLOWED_EDGES)
def test_every_edge_the_table_allows_moves_the_row(env, was: str, now: str) -> None:  # noqa: F811
    """Driven from the table itself, so an edge cannot be added to it without something that exercises that edge."""
    eng, job = _queued(env)
    if was != "queued":
        with eng.begin() as c:  # type: ignore[union-attr]
            c.execute(text("UPDATE stage_runs SET state=:s WHERE project_id=:p AND run_id=:r AND stage_id='ingest'"),
                      {"s": was, "p": job.project_id, "r": job.run_id})
    _move(eng, job, "ingest", now)
    row = _row(eng, job, "ingest")
    assert row.state == now
    if now in stage_state.TERMINAL_STAGE_STATES:
        assert row.ended_at is not None


def test_a_failure_in_a_stage_that_already_ended_leaves_it_as_it_ended(env) -> None:  # noqa: F811
    """The contradiction a resumed attempt reaches, driven directly so it does not need a scanner.

    A checkpoint mismatch is found in a stage the crashed attempt had already completed. The stage completed; the
    attempt failed. Asking the finished stage to move to `failed` is refused by the table, and because the caller does
    this inside its own failure transaction, that refusal used to roll the run's failed state back with it and leave
    the pipeline raising instead of returning a verdict.
    """
    eng, job = _queued(env)
    _move(eng, job, "static_analysis", "running")
    _move(eng, job, "static_analysis", "completed", T0 + timedelta(seconds=5))
    before = _row(eng, job, "static_analysis")
    with eng.begin() as c:  # type: ignore[union-attr]
        stage_state.fail_and_skip(c, job.project_id, job.run_id, "static_analysis", T0 + timedelta(seconds=9),
                             "checkpoint_mismatch")
    assert _row(eng, job, "static_analysis") == before, "a finished stage was rewritten by a failure it did not cause"
    assert _row(eng, job, "report").state == "skipped", "the stages after the failure were not closed"


def test_a_run_whose_failing_stage_had_already_ended_still_ends_failed(env) -> None:  # noqa: F811
    """The pipeline's own failure path, composed as it composes it: the run fails, the stage keeps its ending."""
    eng, job = _queued(env)
    _move(eng, job, "ingest", "running")
    _move(eng, job, "ingest", "completed", T0 + timedelta(seconds=2))
    _move(eng, job, "static_analysis", "running")
    _move(eng, job, "static_analysis", "completed", T0 + timedelta(seconds=4))
    before = _row(eng, job, "static_analysis")
    with eng.begin() as c:  # type: ignore[union-attr]
        c.execute(text("UPDATE review_runs SET state='failed', ended_at=:n WHERE id=:r"), {"n": T0, "r": job.run_id})
        _close_open_stages(c, job, T0, "static_analysis", "checkpoint_mismatch")
    with eng.connect() as c:  # type: ignore[union-attr]
        assert c.execute(text("SELECT state FROM review_runs WHERE id=:r"), {"r": job.run_id}).scalar_one() == "failed"
    assert _row(eng, job, "static_analysis") == before
    assert _row(eng, job, "report").state == "skipped"
