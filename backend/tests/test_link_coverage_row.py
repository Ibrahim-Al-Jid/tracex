"""A stored link the run could not confirm is a coverage record, and never a check (ADR-057, H-2).

The row exists because the owner's declaration exists. It is not a check that ran, so it must not be counted as one, and
it must not produce the "check X was not reviewed" line the limitations section writes for a check: a reader who sees that
sentence is being told a check did not happen, and a link is not a check. It is in the coverage records with its state and
its reason, which is where the run says what it could not confirm.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from tracex.engine.stages.publish import _unnamed_coverage, check_state_counts
from tracex.infrastructure.database import schema
from tracex.modules.reviews import coverage, projection

NOW = datetime(2026, 12, 23, 20, 0, tzinfo=UTC)

CHECK = {"check_id": "CAP-WK-001", "state": "executed", "reason": None, "eligible_count": 4, "reviewed_count": 4}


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
