"""One event loop serves a stage's model work, not one per task (IMP-33).

Every model task called ``asyncio.run``, which builds a loop, runs one coroutine and tears the loop down for each task
in a review. The tasks are sequential by design, so one loop per stage runs them in the same order with the same
cancellation and the same exceptions, and pays the setup once.
"""
from __future__ import annotations

import asyncio

import pytest

from tracex.engine.stages.specialist import one_loop, run_in


def test_two_tasks_share_one_loop() -> None:
    seen: list[int] = []

    async def mark() -> str:
        seen.append(id(asyncio.get_running_loop()))
        return "done"

    with one_loop() as loop:
        assert run_in(loop, mark()) == "done"
        assert run_in(loop, mark()) == "done"
    assert len(seen) == 2 and seen[0] == seen[1], "the second task ran on the loop the first one used"


def test_order_is_the_order_the_tasks_were_given() -> None:
    order: list[str] = []

    async def note(name: str) -> None:
        order.append(name)

    with one_loop() as loop:
        for name in ("first", "second", "third"):
            run_in(loop, note(name))
    assert order == ["first", "second", "third"]


def test_an_exception_reaches_the_caller_unchanged() -> None:
    async def boom() -> None:
        raise ValueError("the provider said no")

    with one_loop() as loop, pytest.raises(ValueError, match="the provider said no"):
        run_in(loop, boom())


def test_the_loop_is_closed_when_the_stage_ends() -> None:
    with one_loop() as loop:
        pass
    assert loop.is_closed()
