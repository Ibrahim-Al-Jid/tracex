"""Z2: the report always states what was not reviewed and why (SEC-010).

Ibrahim's decision of 2026-12-05. The limitation lines were derived one source at a time, so a coverage record in a
state nobody wrote a line for stayed invisible to the reader. `_unnamed_coverage` is derived from the coverage records
themselves and runs after those lines, so a new state cannot silently drop one.
"""
from __future__ import annotations

from typing import Any


# The other half of Ibrahim's Z2 decision: the report always states what was not reviewed and why. The backstop is
# derived from the coverage records, so a state that no limitation line mentions cannot stay invisible.
def _rec(check_id: str, state: str, reason: str | None = None) -> dict[str, Any]:
    return {"check_id": check_id, "state": state, "reason": reason, "eligible_count": 1, "reviewed_count": 1}


def test_a_coverage_record_no_limitation_names_gets_a_line():
    from tracex.modules.reviews.pipeline import _unnamed_coverage

    lines = _unnamed_coverage([_rec("secret_scan", "failed", "timeout"), _rec("sast", "executed")],
                              ["no model analysis: deterministic rules only"])
    assert lines == ["check secret_scan was not reviewed: timeout"]


def test_a_record_that_a_limitation_already_names_is_not_repeated():
    from tracex.modules.reviews.pipeline import _unnamed_coverage

    lines = _unnamed_coverage([_rec("dependency_audit", "skipped", "no lockfile")],
                              ["check dependency_audit skipped: no lockfile"])
    assert lines == []


def test_not_applicable_records_stay_out_because_the_report_lists_them_separately():
    from tracex.modules.reviews.pipeline import _unnamed_coverage

    assert _unnamed_coverage([_rec("iac_scan", "not_applicable", "no IaC files")], []) == []


def test_a_record_with_no_reason_still_says_which_state_it_stopped_in():
    from tracex.modules.reviews.pipeline import _unnamed_coverage

    assert _unnamed_coverage([_rec("dast", "budget_limited")], []) == [
        "check dast was not reviewed: budget_limited"]
