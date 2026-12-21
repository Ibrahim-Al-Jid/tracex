"""What a duplicate reservation is answered with, and what it is not.

Two facts, both about the branch the outage retry reaches. A request that already holds a live reservation is refused
with its own reason, and the gateway answers it with the outage that request recorded, or with a budget refusal when it
recorded none. The recorded-outage half is held by test_r16_seam's strict outage test through the real budget; the other
half is defensive, because the seam refuses a second dispatch of the same request before it gets that far, so it is proved
here against the gateway with a budget that answers as the branch expects.
"""
from __future__ import annotations

import asyncio
import uuid
from typing import Any

from sqlalchemy import Engine
from tests.test_r16_seam import Scripted, _agent_row, _budget, _gateway, _pin, _request, make_world

from tracex.bootstrap import model_seam as seam


class _DuplicateBudget:
    """A budget that says this request already holds its reservation, and records nothing else."""

    remaining_tokens = 1_000_000
    exhausted = False

    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []

    def begin(self, request_id: uuid.UUID) -> bool:
        self.calls.append(("begin", request_id))
        return True

    def try_reserve(self, tokens: int, request_id: uuid.UUID | None = None) -> str:
        self.calls.append(("try_reserve", tokens))
        return "already_reserved"

    def fail(self, request_id: uuid.UUID) -> None:
        self.calls.append(("fail", request_id))

    def complete(self, request_id: uuid.UUID) -> None:
        self.calls.append(("complete", request_id))


def test_a_duplicate_reservation_without_a_recorded_outage_is_a_budget_refusal(engine: Engine) -> None:
    world = make_world(engine)
    agent_run_id = _agent_row(engine, world)
    _pin(engine, world)
    provider = Scripted()
    budget = _DuplicateBudget()
    built = seam.seam_for_run(engine, _gateway(provider), world["project_id"], world["run_id"])
    assert built is not None

    response = asyncio.run(built.generate_for(agent_run_id, budget)(_request(), uuid.uuid4(), None))  # type: ignore[arg-type]

    assert response.status == "error" and response.error is not None
    assert response.error.code == "budget_exceeded"
    assert response.fallback is None  # no outage was recorded for this request, so none is claimed
    assert provider.calls == 0
    # begin, then the one reservation attempt, then the request is marked failed: nothing was charged or sent.
    assert [name for name, _ in budget.calls] == ["begin", "try_reserve", "fail"]


def test_a_request_that_already_has_a_row_is_refused_before_any_reservation(engine: Engine) -> None:
    """The reachable duplicate path through the real budget: begin says no, and nothing is charged or dispatched."""
    world = make_world(engine)
    agent_run_id = _agent_row(engine, world)
    _pin(engine, world)
    provider = Scripted()
    budget = _budget(engine, world)
    request_id = uuid.uuid4()
    assert budget.begin(request_id) is True
    built = seam.seam_for_run(engine, _gateway(provider), world["project_id"], world["run_id"])
    assert built is not None

    response = asyncio.run(built.generate_for(agent_run_id, budget)(_request(), request_id, None))

    assert response.status == "error" and response.error is not None
    assert response.error.code == "duplicate_request"
    assert response.fallback is None
    assert provider.calls == 0
    assert budget.usage.calls == 0
