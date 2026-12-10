"""Every capability that ran has a coverage row, and a capability that did not run says so on its own row.

Phase 5, step 0.3. The step fails if a missing tool can read as a clean result, so the tests here are the row plan: what
a row's target is, what a failed capability writes, and that an agent's own coverage record does not become a row about
a capability.
"""

from __future__ import annotations

from typing import NamedTuple

from tracex.modules.reviews.coverage import CoverageRecord, coverage_row_plan, reason_code


class _File(NamedTuple):
    path: str


CAPABILITIES = {
    "CAP-WK-001-express-session": {"id": "CAP-WK-001-express-session", "tool_id": "semgrep", "tool_version": "1.187.0"},
    "CAP-WK-002-pypi-lockfile": {"id": "CAP-WK-002-pypi-lockfile", "tool_id": "osv-scanner", "tool_version": "2.7.1"},
}
TOOLS = {"semgrep": {"id": "semgrep", "mode": "source_tree", "version": "1.187.0"},
         "osv-scanner": {"id": "osv-scanner", "mode": "lockfiles", "version": "2.7.1"}}
FILES = [_File("server.js"), _File("requirements.lock")]


def test_a_tree_scanner_writes_one_row_for_the_snapshot() -> None:
    records = [CoverageRecord("CAP-WK-001-express-session", "executed", None, 1, 1)]
    rows = coverage_row_plan(CAPABILITIES, FILES, records, {"semgrep": ["server.js"]}, TOOLS)
    assert rows == [{"capability_id": "CAP-WK-001-express-session", "target": ".", "state": "executed",
                     "reason_code": None, "tool_id": "semgrep", "tool_version": "1.187.0"}]


def test_a_lockfile_reader_writes_one_row_for_each_lockfile_it_read() -> None:
    records = [CoverageRecord("CAP-WK-002-pypi-lockfile", "executed", None, 1, 1)]
    rows = coverage_row_plan(CAPABILITIES, FILES, records, {"osv-scanner": ["requirements.lock"]}, TOOLS)
    assert [row["target"] for row in rows] == ["requirements.lock"]
    assert all(row["state"] == "executed" and row["reason_code"] is None for row in rows)


def test_a_capability_that_did_not_run_writes_failed_with_a_reason() -> None:
    """A missing binary is failed, with the reason on the row: never an empty result a reader takes for clean."""
    records = [CoverageRecord("CAP-WK-001-express-session", "failed", "tool_missing", 1, 0)]
    rows = coverage_row_plan(CAPABILITIES, FILES, records, {}, TOOLS)
    assert rows == [{"capability_id": "CAP-WK-001-express-session", "target": ".", "state": "failed",
                     "reason_code": "tool_missing", "tool_id": "semgrep", "tool_version": "1.187.0"}]


def test_every_capability_that_ran_has_a_row() -> None:
    records = [CoverageRecord("CAP-WK-001-express-session", "executed", None, 1, 1),
               CoverageRecord("CAP-WK-002-pypi-lockfile", "executed", None, 1, 1)]
    rows = coverage_row_plan(CAPABILITIES, FILES, records,
                             {"semgrep": ["server.js"], "osv-scanner": ["requirements.lock"]}, TOOLS)
    assert {row["capability_id"] for row in rows} == set(CAPABILITIES)


def test_an_agents_own_coverage_record_is_not_a_capability_row() -> None:
    records = [CoverageRecord("agent:reviewer", "executed", None, 0, 0)]
    assert coverage_row_plan(CAPABILITIES, FILES, records, {}, TOOLS) == []


def test_a_declared_skip_keeps_its_reason_as_a_code() -> None:
    records = [CoverageRecord("CAP-WK-002-pypi-lockfile", "skipped", "no lockfile in the snapshot", 0, 0,
                              declared=True)]
    rows = coverage_row_plan(CAPABILITIES, FILES, records, {}, TOOLS)
    assert rows[0]["state"] == "skipped"
    assert rows[0]["reason_code"] == "no_lockfile_in_the_snapshot"


def test_a_reason_code_fits_the_column() -> None:
    assert len(reason_code("a sentence " * 40)) <= 64
    assert reason_code(None) == "unrecorded_reason"
