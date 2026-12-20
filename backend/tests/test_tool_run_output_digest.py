"""The digest of a tool run's stored output is a column, and it is a digest or nothing.

``tool_runs`` kept the key and version of a tool's own output and no digest of the bytes, so a verifying read of that
output had nothing to compare against and the version name - a 16-hex prefix - was the only trace (ERR-18). This pins
the column's contract: a full lowercase SHA-256 in hex, and null where there is nothing to verify against, because a row
written before the column existed has no digest to fill it from.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from helpers import make_world
from tracex.modules.reviews import stages as stage_rows

DIGEST = "a" * 64


def _insert(engine, world, digest):  # type: ignore[no-untyped-def]
    with engine.begin() as c:
        stage_rows.queue(c, world["project_id"], world["run_id"])
        stage = stage_rows.stage_run_id(c, world["project_id"], world["run_id"], stage_rows.STATIC_ANALYSIS)
        return c.execute(
            text("INSERT INTO tool_runs(project_id,run_id,stage_run_id,tool_id,tool_version,config_digest,state,"
                 "output_digest) VALUES (:p,:r,:s,'semgrep','1','d','completed',:d) RETURNING id"),
            {"p": world["project_id"], "r": world["run_id"], "s": stage, "d": digest}).scalar_one()


def test_a_tool_run_carries_the_digest_of_its_stored_output(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine)
    tool_run_id = _insert(engine, world, DIGEST)
    with engine.begin() as c:
        assert c.execute(text("SELECT output_digest FROM tool_runs WHERE id=:i"), {"i": tool_run_id}).scalar() == DIGEST


def test_a_run_that_stored_no_output_has_no_digest(engine) -> None:  # type: ignore[no-untyped-def]
    """Null is the state of every row written before the column existed, and it means unverified."""
    world = make_world(engine)
    tool_run_id = _insert(engine, world, None)
    with engine.begin() as c:
        assert c.execute(text("SELECT output_digest FROM tool_runs WHERE id=:i"), {"i": tool_run_id}).scalar() is None


@pytest.mark.parametrize("bad", ["", "abc", DIGEST[:16], DIGEST.upper(), DIGEST + "0"])
def test_a_value_that_is_not_a_full_digest_is_refused(engine, bad: str) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine)
    with pytest.raises(IntegrityError):
        _insert(engine, world, bad)


def test_a_second_digest_records_the_output_before_it_was_cut(engine) -> None:  # type: ignore[no-untyped-def]
    """IMP-21: what the tool said, beside what was stored, and never the same column."""
    world = make_world(engine)
    with engine.begin() as c:
        stage_rows.queue(c, world["project_id"], world["run_id"])
        stage = stage_rows.stage_run_id(c, world["project_id"], world["run_id"], stage_rows.STATIC_ANALYSIS)
        tool_run_id = c.execute(
            text("INSERT INTO tool_runs(project_id,run_id,stage_run_id,tool_id,tool_version,config_digest,state,"
                 "output_digest,untruncated_output_digest) "
                 "VALUES (:p,:r,:s,'semgrep','1','d','completed',:d,:u) RETURNING id"),
            {"p": world["project_id"], "r": world["run_id"], "s": stage, "d": DIGEST, "u": "b" * 64}).scalar_one()
    with engine.begin() as c:
        row = c.execute(text("SELECT output_digest, untruncated_output_digest FROM tool_runs WHERE id=:i"),
                        {"i": tool_run_id}).one()
    assert row.output_digest == DIGEST and row.untruncated_output_digest == "b" * 64


def test_the_untruncated_digest_is_a_digest_or_nothing(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine)
    with engine.begin() as c:
        stage_rows.queue(c, world["project_id"], world["run_id"])
        stage = stage_rows.stage_run_id(c, world["project_id"], world["run_id"], stage_rows.STATIC_ANALYSIS)
        tool_run_id = c.execute(
            text("INSERT INTO tool_runs(project_id,run_id,stage_run_id,tool_id,tool_version,config_digest,state) "
                 "VALUES (:p,:r,:s,'semgrep','1','d','completed') RETURNING id"),
            {"p": world["project_id"], "r": world["run_id"], "s": stage}).scalar_one()
        assert c.execute(text("SELECT untruncated_output_digest FROM tool_runs WHERE id=:i"),
                         {"i": tool_run_id}).scalar() is None
    with pytest.raises(IntegrityError), engine.begin() as c:
        c.execute(text("UPDATE tool_runs SET untruncated_output_digest='nothex' WHERE id=:i"), {"i": tool_run_id})
