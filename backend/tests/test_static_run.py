"""The serial baseline of the static-analysis stage (R1.7, F3): what any other way of running the tools must match."""
from __future__ import annotations

import pytest

from tracex.deterministic.dispatch.failure import ToolCancelled
from tracex.deterministic.dispatch.run_all import run_tools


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


def test_a_cancel_does_not_hide_a_real_failure_in_the_parallel_form():
    """Fails if the first failure in tool order is raised whatever it is. One tool failing makes the others report a
    cancel, so with the cancel first in tool order a genuine failure was reported as a cancelled run."""
    def run_one(tool_id, stop):
        if tool_id == "a":
            raise ToolCancelled()  # what the failing sibling causes, and first in tool order
        raise RuntimeError("b failed")

    with pytest.raises(RuntimeError, match="b failed"):
        run_tools(["a", "b"], run_one, lambda: False, parallelism=2)


def test_a_cancel_is_raised_when_every_failure_is_one():
    """The other half: when nothing else failed, a cancel is the answer, which is what a stop asked for looks like."""
    def run_one(tool_id, stop):
        raise ToolCancelled()

    with pytest.raises(ToolCancelled):
        run_tools(["a", "b"], run_one, lambda: False, parallelism=2)
