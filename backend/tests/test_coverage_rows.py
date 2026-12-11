"""Every check writes a coverage row for each target it was pointed at, and a check that did not run says so.

Phase 5, step 0.3. The step fails if a missing tool, or a lockfile nobody opened, can read as a clean result, so the
tests here are the row plan: what a row's target is, what a check that did not run writes, and that the row keeps the
record's own state rather than translating it into a second vocabulary.
"""

from __future__ import annotations

from typing import NamedTuple

from tracex.modules.reviews.coverage import CoverageRecord, coverage_from_rows, coverage_rows


class _File(NamedTuple):
    path: str
    language: str


CAPABILITIES = {
    "CAP-WK-001-express-session": {"id": "CAP-WK-001-express-session", "tool_id": "semgrep",
                                   "applicability": {"requires_languages": ["javascript"]}},
    "CAP-WK-002-pypi-lockfile": {"id": "CAP-WK-002-pypi-lockfile", "tool_id": "osv-scanner",
                                 "applicability": {"requires_any_file_named": ["requirements.lock", "poetry.lock"]}},
}
TOOLS = {"semgrep": {"id": "semgrep", "mode": "source_tree"},
         "osv-scanner": {"id": "osv-scanner", "mode": "lockfiles"}}
FILES = [_File("server.js", "javascript"), _File("requirements.lock", None), _File("poetry.lock", None)]


def test_a_tree_scanner_writes_one_row_for_the_snapshot() -> None:
    records = [CoverageRecord("CAP-WK-001-express-session", "executed", None, 1, 1)]
    rows = coverage_rows(CAPABILITIES, FILES, records, {"semgrep": ["server.js"]}, TOOLS)
    assert rows == [{"check_id": "CAP-WK-001-express-session", "target": ".", "state": "executed", "reason": None,
                     "eligible_count": 1, "reviewed_count": 1, "config_path": None}]


def test_a_lockfile_reader_writes_a_row_for_every_lockfile_and_says_which_it_did_not_read() -> None:
    """The gain the target column buys: a reader that opened one of two lockfiles cannot leave the other unmentioned."""
    records = [CoverageRecord("CAP-WK-002-pypi-lockfile", "executed", None, 2, 1)]
    rows = coverage_rows(CAPABILITIES, FILES, records, {"osv-scanner": ["requirements.lock"]}, TOOLS)
    assert [(row["target"], row["state"], row["reason"]) for row in rows] == [
        ("poetry.lock", "skipped", "osv-scanner did not read poetry.lock"),
        ("requirements.lock", "executed", None)]
    assert [(row["eligible_count"], row["reviewed_count"]) for row in rows] == [(1, 0), (1, 1)]


def test_a_check_that_did_not_run_writes_its_own_state_and_reason() -> None:
    """A missing binary is failed, with the reason on the row: never an empty result a reader takes for clean."""
    records = [CoverageRecord("CAP-WK-001-express-session", "failed", "tool_missing", 1, 0)]
    rows = coverage_rows(CAPABILITIES, FILES, records, {}, TOOLS)
    assert rows == [{"check_id": "CAP-WK-001-express-session", "target": ".", "state": "failed",
                     "reason": "tool_missing", "eligible_count": 1, "reviewed_count": 0, "config_path": None}]


def test_a_check_that_did_not_run_writes_one_row_whatever_it_could_have_read() -> None:
    records = [CoverageRecord("CAP-WK-002-pypi-lockfile", "skipped", "no lockfile in the snapshot", 0, 0,
                              declared=True)]
    rows = coverage_rows(CAPABILITIES, FILES, records, {}, TOOLS)
    assert [(row["target"], row["state"], row["reason"]) for row in rows] == [
        (".", "skipped", "no lockfile in the snapshot")]


def test_a_reader_that_read_every_target_writes_one_row_with_the_record_s_counts() -> None:
    """Nothing went unread, so there is nothing to say per target: the snapshot row carries the check's numbers."""
    records = [CoverageRecord("CAP-WK-002-pypi-lockfile", "executed", None, 2, 2)]
    rows = coverage_rows(CAPABILITIES, FILES, records,
                         {"osv-scanner": ["requirements.lock", "poetry.lock"]}, TOOLS)
    assert [(row["target"], row["state"], row["eligible_count"], row["reviewed_count"]) for row in rows] == [
        (".", "executed", 2, 2)]


def test_the_record_s_state_is_carried_through_not_translated() -> None:
    """Six states on the record, six in the row: ``budget_limited`` stays itself rather than becoming a second word."""
    records = [CoverageRecord("CAP-WK-001-express-session", "budget_limited", "budget exhausted", 4, 1)]
    rows = coverage_rows(CAPABILITIES, FILES, records, {}, TOOLS)
    assert [(row["state"], row["reason"]) for row in rows] == [("budget_limited", "budget exhausted")]


def test_a_check_with_nothing_to_point_at_writes_the_snapshot() -> None:
    records = [CoverageRecord("CAP-WK-002-pypi-lockfile", "not_applicable", "no lockfile", 0, 0, declared=True)]
    rows = coverage_rows(CAPABILITIES, [_File("server.js", "javascript")], records, {}, TOOLS)
    assert [(row["target"], row["state"]) for row in rows] == [(".", "not_applicable")]


def test_a_record_that_is_not_a_capability_still_writes_a_row() -> None:
    """A framework the engine does not support is a record with no capability behind it, and it still has to say so."""
    records = [CoverageRecord("framework:fastify", "unsupported", "framework not supported in R1", 0, 0)]
    rows = coverage_rows(CAPABILITIES, FILES, records, {}, TOOLS)
    assert rows == [{"check_id": "framework:fastify", "target": ".", "state": "unsupported",
                     "reason": "framework not supported in R1", "eligible_count": 0, "reviewed_count": 0,
                     "config_path": None}]


def test_a_check_that_does_not_apply_is_not_executed_because_its_tool_read_the_file() -> None:
    """The record's verdict is the row's verdict: a tool reading a file does not make a check that does not apply run."""
    records = [CoverageRecord("CAP-WK-002-pypi-lockfile", "not_applicable", "no dependency manager declared", 2, 0)]
    rows = coverage_rows(CAPABILITIES, FILES, records,
                         {"osv-scanner": ["requirements.lock", "poetry.lock"]}, TOOLS)
    assert [(row["target"], row["state"], row["reason"]) for row in rows] == [
        (".", "not_applicable", "no dependency manager declared")]


class _Row(NamedTuple):
    check_id: str
    target: str
    state: str
    reason: str | None
    eligible_count: int
    reviewed_count: int
    config_path: str | None = None


def test_a_whole_row_folds_back_to_the_record_it_came_from() -> None:
    rows = [_Row("CAP-WK-001-express-session", ".", "executed", None, 4, 4)]
    folded = coverage_from_rows(rows)
    assert folded["records"] == [{"check_id": "CAP-WK-001-express-session", "state": "executed", "reason": None,
                                  "eligible_count": 4, "reviewed_count": 4}]
    assert folded["counts"] == {"executed": 1}


def test_a_check_split_across_targets_folds_to_one_skipped_record() -> None:
    """A lockfile reader that read two of three writes three rows; the check it came from is skipped, with its counts."""
    rows = [_Row("CAP-WK-002-pypi-lockfile", "requirements.lock", "executed", None, 1, 1),
            _Row("CAP-WK-002-pypi-lockfile", "poetry.lock", "executed", None, 1, 1),
            _Row("CAP-WK-002-pypi-lockfile", "Pipfile.lock", "skipped", "osv-scanner did not read Pipfile.lock", 1, 0)]
    record = coverage_from_rows(rows)["records"][0]
    assert (record["state"], record["eligible_count"], record["reviewed_count"]) == ("skipped", 3, 2)
    assert record["reason"] == "osv-scanner did not read Pipfile.lock"


def test_the_counts_are_the_records_and_not_the_rows() -> None:
    rows = [_Row("CAP-A", ".", "executed", None, 1, 1), _Row("CAP-B", ".", "not_applicable", "no files", 0, 0),
            _Row("agent:AGT-001", ".", "executed", None, 2, 2)]
    folded = coverage_from_rows(rows)
    assert folded["counts"] == {"executed": 2, "not_applicable": 1}
    assert [record["check_id"] for record in folded["records"]] == ["CAP-A", "CAP-B", "agent:AGT-001"]


def test_no_rows_is_no_answer() -> None:
    assert coverage_from_rows([]) == {"counts": {}, "records": []}
