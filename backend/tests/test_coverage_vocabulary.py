"""The coverage vocabulary in code is the one the table allows (ERR-20).

The record's own comment listed three states, the row writer's docstring said six, and the CHECK constraint has allowed
seven since ``unclaimed`` was added. None of that changed what a run wrote, but a reader of the module could not tell
which states existed. One tuple now names them, and this test reads the migrations to hold it to the constraint.
"""
from __future__ import annotations

import re
from pathlib import Path

from tracex.modules.reviews.coverage import COVERAGE_STATES

VERSIONS = Path(__file__).resolve().parents[1] / "migrations" / "versions"


def _states_in_constraint() -> set[str]:
    found: set[str] = set()
    for path in sorted(VERSIONS.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r"ck_coverage_records_state CHECK \(state IN \(([^)]*)\)\)", text):
            found |= set(re.findall(r"['\"]([a-z_]+)['\"]", match.group(1)))
        for match in re.finditer(r"_STATES = \(([^)]*)\)", text):
            found |= set(re.findall(r"['\"]([a-z_]+)['\"]", match.group(1)))
    return found


def test_the_code_and_the_table_name_the_same_states() -> None:
    assert set(COVERAGE_STATES) == _states_in_constraint()
    assert "unclaimed" in COVERAGE_STATES, "the state migration 0032 added is part of the vocabulary"
    assert "not_executed" not in COVERAGE_STATES, "the state the table has never allowed is not one of them"


def test_every_tool_status_maps_to_one_coverage_state() -> None:
    """The mapping is total and one-directional: a tool outcome becomes a coverage state, never the reverse."""
    from tracex.deterministic.dispatch.status import ToolStatus
    from tracex.modules.reviews.coverage import TOOL_STATUS_TO_COVERAGE, CoverageState, coverage_state_for

    assert {status.value for status in ToolStatus} == set(TOOL_STATUS_TO_COVERAGE)
    assert coverage_state_for("timeout") == CoverageState.FAILED
    assert coverage_state_for("ok") == CoverageState.EXECUTED
    assert coverage_state_for("no_targets") == CoverageState.SKIPPED
    assert coverage_state_for("something nobody defined") == CoverageState.FAILED
    assert {state.value for state in CoverageState} == set(COVERAGE_STATES)
