"""Run the static-analysis tools of one review (R1.7, F3).

This is the serial baseline: the tools run in the order given, in this thread, exactly as the pipeline ran them before
this module existed. It is a named seam so the parallel form (next change) has one place to replace and one
behaviour to be compared with. ``tests/test_static_run.py`` fixes the baseline: order, first failure and cancel.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence


def run_tools[T](tool_ids: Sequence[str], run_one: Callable[[str, Callable[[], bool]], T],
              should_stop: Callable[[], bool]) -> list[T]:
    """Run ``run_one(tool_id, should_stop)`` for every tool and return the results in ``tool_ids`` order."""
    return [run_one(tool_id, should_stop) for tool_id in tool_ids]
