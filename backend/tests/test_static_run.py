"""The serial baseline of the static-analysis stage (R1.7, F3): what any other way of running the tools must match."""
from __future__ import annotations

import pytest

from tracex.modules.reviews.static_run import run_tools


def test_results_come_back_in_the_order_the_tools_were_given():
    assert run_tools(["osv-scanner", "semgrep"], lambda tool_id, stop: tool_id.upper(), lambda: False) == ["OSV-SCANNER", "SEMGREP"]


def test_no_tools_is_an_empty_result_not_an_error():
    assert run_tools([], lambda tool_id, stop: tool_id, lambda: False) == []


def test_tools_run_one_after_another_and_a_failure_stops_the_rest():
    ran: list[str] = []

    def run_one(tool_id, stop):
        ran.append(tool_id)
        if tool_id == "b":
            raise RuntimeError("b failed")
        return tool_id

    with pytest.raises(RuntimeError, match="b failed"):
        run_tools(["a", "b", "c"], run_one, lambda: False)
    assert ran == ["a", "b"]


def test_the_cancel_check_reaches_every_tool():
    seen: list[bool] = []
    run_tools(["a", "b"], lambda tool_id, stop: seen.append(stop()), lambda: True)
    assert seen == [True, True]
