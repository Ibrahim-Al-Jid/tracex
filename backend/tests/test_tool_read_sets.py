"""What a tool reported reading, and what nobody can say (IMP-01, ERR-01).

A tree scanner is handed the whole snapshot. That is what it was given, not what it read: gitleaks and trivy report
what they found and say nothing about the files they opened. The dispatcher used to fill the read set with every file
in the snapshot, and coverage then reported "executed, every eligible file reviewed" for a tool that never claimed it.

The three claims these tests pin: a tool that reports no read set carries none (``None``, not an empty list, and not
the tree); merging invocations cannot turn "nobody can say" into a read set; and coverage records such a check as
executed with no file count, with the reason saying so, without making the run partial.
"""

from __future__ import annotations

from tracex.core.snapshot import SnapshotFile
from tracex.deterministic.dispatch.runner import ToolResult, merge_results
from tracex.modules.reviews.coverage import compute_coverage, coverage_from_rows, coverage_rows

FILES = [SnapshotFile("app.js", "a" * 64, 10, "javascript"), SnapshotFile("Dockerfile", "b" * 64, 5, "dockerfile")]

GITLEAKS = {"id": "CAP-WK-025-generic-api-key", "tool_id": "gitleaks", "rule_id": "gitleaks.generic-api-key",
            "applicability": {"when_missing": {"state": "skipped", "reason": "the uploaded source has no files to scan"}},
            "languages": ["any"]}
TRIVY = {"id": "CAP-WK-026-dockerfile-root-user", "tool_id": "trivy", "rule_id": "trivy.dockerfile-root-user",
         "applicability": {"requires_any_file_named": ["Dockerfile"], "not_applicable_reason": "no Dockerfile"},
         "languages": ["dockerfile"]}
TOOLS = {"gitleaks": {"id": "gitleaks", "target_mode": "source_tree"},
         "trivy": {"id": "trivy", "target_mode": "source_tree"}}


def test_a_tree_scanner_that_reports_no_read_set_carries_none() -> None:
    result = ToolResult("gitleaks", "8.30.1", "ok", 10, 5, 100, scanned_paths=None)
    assert result.scanned_paths is None


def test_merging_cannot_invent_a_read_set_from_one_unknown_invocation() -> None:
    known = ToolResult("trivy", "0.60.0", "ok", 10, 5, 100, scanned_paths=["Dockerfile"])
    unknown = ToolResult("trivy", "0.60.0", "ok", 10, 5, 100, scanned_paths=None)
    assert merge_results([known, unknown]).scanned_paths is None
    assert merge_results([known, known]).scanned_paths == ["Dockerfile"]


def test_coverage_says_the_tool_does_not_report_its_files_instead_of_counting_the_tree() -> None:
    records = {rec.check_id: rec for rec in compute_coverage(
        {GITLEAKS["id"]: GITLEAKS}, FILES, {f.path for f in FILES}, tool_scanned={"gitleaks": None})}
    record = records[GITLEAKS["id"]]
    assert record.state == "executed", "the check ran; that is not in doubt"
    assert (record.eligible, record.reviewed) == (2, 0), "two files were eligible and no file count is claimed"
    assert record.reason and "does not report which files it read" in record.reason


def test_a_tool_that_reads_nothing_is_still_reported_as_reading_nothing() -> None:
    """The two answers stay apart: an empty read set is a fact about the run, not an unknown."""
    records = {rec.check_id: rec for rec in compute_coverage(
        {TRIVY["id"]: TRIVY}, FILES, set(), tool_scanned={"trivy": []})}
    record = records[TRIVY["id"]]
    assert record.state == "skipped"
    assert "read none of the eligible files" in (record.reason or "")


def test_an_unreported_read_set_writes_one_row_and_does_not_make_the_run_partial() -> None:
    records = compute_coverage({GITLEAKS["id"]: GITLEAKS}, FILES, {f.path for f in FILES},
                               tool_scanned={"gitleaks": None})
    rows = coverage_rows({GITLEAKS["id"]: GITLEAKS}, FILES, records, {"gitleaks": None}, TOOLS)
    assert len(rows) == 1 and rows[0]["target"] == "."
    assert rows[0]["state"] == "executed" and rows[0]["reviewed_count"] == 0
    folded = coverage_from_rows([type("Row", (), row) for row in rows])
    assert folded["records"][0]["state"] == "executed"
    assert "skipped" not in folded["counts"], "a check that ran and cannot be counted is not a gap in the run"
