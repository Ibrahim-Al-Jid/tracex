"""A stored link the run could not confirm is a coverage record, and never a check (ADR-057, H-2).

The row exists because the owner's declaration exists. It is not a check that ran, so it must not be counted as one, and
it must not produce the "check X was not reviewed" line the limitations section writes for a check: a reader who sees that
sentence is being told a check did not happen, and a link is not a check. It is in the coverage records with its state and
its reason, which is where the run says what it could not confirm.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from helpers import make_world
from tracex.engine.stages.publish import _unnamed_coverage, check_state_counts
from tracex.infrastructure.database import schema
from tracex.modules.reviews import coverage, projection

NOW = datetime(2026, 12, 23, 20, 0, tzinfo=UTC)

CHECK = {"check_id": "CAP-WK-001", "state": "executed", "reason": None, "eligible_count": 4, "reviewed_count": 4}

LEFT, RIGHT = "av-left", "av-right"

#: The write the publish stage makes for a coverage row: the row is named by the run, the scope, the check id and the
#: target, so a second verdict replaces the first instead of being refused by the unique key.
LINK_WRITE = text(
    "INSERT INTO coverage_records(project_id,run_id,scope_id,check_id,target,state,reason,eligible_count,"
    "reviewed_count,config_path) VALUES (:p,:r,:s,:k,:t,:st,:re,:e,:rv,:cp) "
    "ON CONFLICT (run_id,scope_id,check_id,target) DO UPDATE SET state=EXCLUDED.state, reason=EXCLUDED.reason, "
    "eligible_count=EXCLUDED.eligible_count, reviewed_count=EXCLUDED.reviewed_count, "
    "config_path=EXCLUDED.config_path")

#: The statement the publish stage runs today for every row of the loop, kept here only to show what it does with a
#: second verdict for the same pair. It is not a copy to edit: the change belongs in that file.
PLAIN_INSERT = text(
    "INSERT INTO coverage_records(project_id,run_id,scope_id,check_id,target,state,reason,eligible_count,"
    "reviewed_count,config_path) VALUES (:p,:r,:s,:k,:t,:st,:re,:e,:rv,:cp)")


def _rows_for(*links: coverage.UnverifiedLink) -> list[dict[str, Any]]:
    """The rows the publish loop would iterate for these links, built the way the stage builds them."""
    records = coverage.compute_coverage({}, [], set(), unverified_links=list(links))
    return coverage.coverage_rows({}, [], records)


def _write(engine: Engine, world: dict[str, Any], row: dict[str, Any], statement: Any = LINK_WRITE) -> None:
    with engine.begin() as c:
        c.execute(statement, {"p": world["project_id"], "r": world["run_id"], "s": world["scope_id"],
                              "k": row["check_id"], "t": row["target"], "st": row["state"],
                              "re": row["reason"], "e": row["eligible_count"], "rv": row["reviewed_count"],
                              "cp": row["config_path"]})


@pytest.fixture()
def world(engine: Engine) -> dict[str, Any]:
    return make_world(engine)


def _link_row(reason: str = "the right-hand version is not in this project") -> dict[str, Any]:
    record = coverage.link_coverage_record("av-left", "av-right", reason=reason)
    return {"check_id": record.check_id, "state": record.state, "reason": record.reason,
            "eligible_count": record.eligible, "reviewed_count": record.reviewed}


def _inputs(records: list[dict[str, Any]]) -> projection.ReportInputs:
    return projection.ReportInputs(
        run_id="run-1", scan_id="scan-1", project_id="proj-1", project_name="demo", asset_id="asset-1",
        asset_name="demo-src", artifact_version_id="av-1", scope_id="scope-1", partial=False, generated_at=NOW,
        snapshot_digest="d" * 64, occurrences=[], counts=check_state_counts(records), coverage_records=records,
        inapplicable=[], exclusions=[], comparison={}, limitations=[], code_index={}, manifest=None, fallbacks=[],
        model={"enabled": False},
    )


def test_the_link_row_is_the_prefix_and_the_ordered_pair() -> None:
    assert coverage.link_check_id("av-left", "av-right") == "artifact-link:av-left:av-right"
    assert coverage.is_link_row(coverage.link_check_id("av-left", "av-right"))
    assert not coverage.is_link_row("CAP-WK-001")


def test_the_link_row_is_in_the_records_with_its_state_and_reason() -> None:
    row = _link_row()
    body = projection.build_payload(_inputs([CHECK, row]))

    assert row in body["coverage"]["records"]
    stored = next(rec for rec in body["coverage"]["records"] if rec["check_id"] == row["check_id"])
    assert stored["state"] == "unverified"
    assert stored["reason"] == "the right-hand version is not in this project"


def test_the_link_row_is_not_in_the_check_counts_the_report_publishes() -> None:
    """`checks_by_state` is the report's own number for what ran, so a link must not move it."""
    counts = check_state_counts([CHECK, _link_row()])

    assert "unverified" not in counts
    assert counts == {"executed": 1}
    assert projection.build_payload(_inputs([CHECK, _link_row()]))["coverage"]["counts"] == {"executed": 1}


def test_the_link_row_does_not_write_a_check_that_was_not_reviewed() -> None:
    lines = _unnamed_coverage([CHECK, _link_row()], [])

    assert lines == []
    # The same row shape, with a check's id, still gets its line: the exclusion is the prefix, not the state.
    unverified_check = {**CHECK, "check_id": "CAP-WK-002", "state": "unverified", "reason": "could not read"}
    assert _unnamed_coverage([CHECK, unverified_check], []) == [
        "check CAP-WK-002 was not reviewed: could not read"]


def test_unverified_is_the_eighth_state_and_no_check_reaches_it() -> None:
    assert schema.COVERAGE_STATES == ("executed", "skipped", "unsupported", "not_applicable", "failed",
                                      "budget_limited", "unclaimed", "unverified")
    assert coverage.CoverageState.UNVERIFIED not in set(coverage.TOOL_STATUS_TO_COVERAGE.values())
    assert {state.value for state in coverage.CoverageState} == set(schema.COVERAGE_STATES)


def test_the_publish_loop_iterates_the_link_row() -> None:
    """The stage's own loop is what writes it: the row comes out of `coverage_rows`, not from a writer of its own."""
    assert _rows_for(coverage.UnverifiedLink(LEFT, RIGHT, "link.declared_unchecked")) == [
        {"check_id": "artifact-link:av-left:av-right", "target": ".", "state": "unverified",
         "reason": "link.declared_unchecked", "eligible_count": 0, "reviewed_count": 0, "config_path": None}]


def test_the_link_record_reaches_the_report_body_and_never_the_check_counts() -> None:
    records = coverage.compute_coverage(
        {}, [], set(), unverified_links=[coverage.UnverifiedLink(LEFT, RIGHT, "link.declared_unchecked")])
    body = [{"check_id": rec.check_id, "state": rec.state, "reason": rec.reason,
             "eligible_count": rec.eligible, "reviewed_count": rec.reviewed} for rec in records]

    assert [rec["check_id"] for rec in body] == ["artifact-link:av-left:av-right"]
    assert check_state_counts(body) == {}


def test_a_re_verification_keeps_the_same_row_and_carries_the_later_reason() -> None:
    """ADR-057: one ordered pair is one statement, so its row's identity does not move when the verdict is taken again."""
    first = _rows_for(coverage.UnverifiedLink(LEFT, RIGHT, "link.declared_unchecked"))
    again = _rows_for(coverage.UnverifiedLink(LEFT, RIGHT, "link.digest_mismatch"))

    assert [(row["check_id"], row["target"]) for row in first] == [(row["check_id"], row["target"]) for row in again]
    both = _rows_for(coverage.UnverifiedLink(LEFT, RIGHT, "link.declared_unchecked"),
                     coverage.UnverifiedLink(LEFT, RIGHT, "link.digest_mismatch"))
    assert len(both) == 1
    assert both[0]["reason"] == "link.digest_mismatch"
    # Two pairs stay two rows: the pair is the identity, not the run's single answer about links.
    assert len(_rows_for(coverage.UnverifiedLink(LEFT, RIGHT, "link.target_missing"),
                         coverage.UnverifiedLink(RIGHT, LEFT, "link.target_missing"))) == 2


def test_the_link_row_is_not_in_the_status_counts_but_stays_in_its_records() -> None:
    link_row = _rows_for(coverage.UnverifiedLink(LEFT, RIGHT, "link.declared_unchecked"))[0]
    check_row = {**CHECK, "target": ".", "config_path": None}
    folded = coverage.coverage_from_rows([type("Row", (), row) for row in (check_row, link_row)])

    assert folded["counts"] == {"executed": 1}
    assert [rec["check_id"] for rec in folded["records"]] == ["CAP-WK-001", "artifact-link:av-left:av-right"]
    assert folded["records"][1]["state"] == "unverified"


def test_a_re_verification_updates_the_row_the_first_verdict_wrote(engine: Engine, world: dict[str, Any]) -> None:
    """The same pair written twice is one row holding the last verdict, which is the write the publish stage needs."""
    _write(engine, world, _rows_for(coverage.UnverifiedLink(LEFT, RIGHT, "link.declared_unchecked"))[0])
    _write(engine, world, _rows_for(coverage.UnverifiedLink(LEFT, RIGHT, "link.digest_mismatch"))[0])

    with engine.connect() as c:
        rows = c.execute(text("SELECT check_id, target, state, reason FROM coverage_records "
                              "WHERE run_id=:r AND scope_id=:s"),
                         {"r": world["run_id"], "s": world["scope_id"]}).all()
    assert rows == [("artifact-link:av-left:av-right", ".", "unverified", "link.digest_mismatch")]


def test_the_insert_publish_runs_today_refuses_the_second_verdict(engine: Engine, world: dict[str, Any]) -> None:
    """Why that write has to become an upsert: a plain INSERT raises instead of replacing the verdict.

    The change belongs in ``engine/stages/publish.py``, which this change does not edit; the test pins what the row's
    identity does to the statement that file runs today.
    """
    _write(engine, world, _rows_for(coverage.UnverifiedLink(LEFT, RIGHT, "link.declared_unchecked"))[0])
    with pytest.raises(IntegrityError, match="uq_coverage_records_run_id_scope_id_check_id_target"):
        _write(engine, world, _rows_for(coverage.UnverifiedLink(LEFT, RIGHT, "link.digest_mismatch"))[0], PLAIN_INSERT)
