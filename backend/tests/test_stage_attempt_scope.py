"""A stage move is scoped to the attempt the run is on (UNC-05, IMP-42).

`stage_runs` is unique on `(project_id, run_id, stage_id, attempt)` and every row was written with the default attempt,
so nothing was wrong while one attempt existed. `move()` selected and updated every row for the stage with no attempt
predicate: the first writer to create a second attempt row would have had one move rewrite both rows in place.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import text

from helpers import make_world
from tracex.modules.reviews import stages as stage_rows

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _states(engine, world, stage_id: str) -> dict[int, str]:  # type: ignore[no-untyped-def]
    with engine.begin() as c:
        rows = c.execute(text("SELECT attempt, state FROM stage_runs WHERE project_id=:p AND run_id=:r "
                              "AND stage_id=:g ORDER BY attempt"),
                         {"p": world["project_id"], "r": world["run_id"], "g": stage_id}).all()
    return {row.attempt: row.state for row in rows}


def test_a_stage_row_is_written_with_the_run_s_attempt(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine)
    with engine.begin() as c:
        stage_rows.queue(c, world["project_id"], world["run_id"])
    assert _states(engine, world, stage_rows.STATIC_ANALYSIS) == {1: "queued"}


def test_a_second_attempt_row_is_not_moved_by_the_first_attempt_s_writer(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine)
    with engine.begin() as c:
        stage_rows.queue(c, world["project_id"], world["run_id"])
        # A second attempt row, which is legal under the unique key and which no writer creates today.
        c.execute(text("INSERT INTO stage_runs(project_id,run_id,stage_id,state,attempt) "
                       "VALUES (:p,:r,:g,'queued',2)"),
                  {"p": world["project_id"], "r": world["run_id"], "g": stage_rows.STATIC_ANALYSIS})
    with engine.begin() as c:
        stage_rows.move(c, world["project_id"], world["run_id"], stage_rows.STATIC_ANALYSIS, "running", NOW)
    assert _states(engine, world, stage_rows.STATIC_ANALYSIS) == {1: "running", 2: "queued"}


def test_moving_a_stage_for_a_run_that_is_not_there_writes_nothing(engine) -> None:  # type: ignore[no-untyped-def]
    """The run row is what says which attempt is current, so with no run row there is nothing to move.

    A move that cannot say which attempt it is moving used to move every row for the stage; now it moves none, which is
    the same answer as a run with no stage row rather than a write against whatever happens to be in the table.
    """
    world = make_world(engine)
    with engine.begin() as c:
        stage_rows.queue(c, world["project_id"], world["run_id"])
    before = _states(engine, world, stage_rows.STATIC_ANALYSIS)
    with engine.begin() as c:
        stage_rows.move(c, world["project_id"], uuid.uuid4(), stage_rows.STATIC_ANALYSIS, "running", NOW)
    assert _states(engine, world, stage_rows.STATIC_ANALYSIS) == before == {1: "queued"}
