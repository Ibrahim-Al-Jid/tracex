"""ERR-42's gateway wording: one task that stops on our fault says so, and nothing wider moves.

The whole-review sentence ("the review was stopped and nothing was published") is true of a failed review and untrue of
one failed task inside a review that carries on, so a failed task gets its own fixed sentence. These three tests hold the
branch to that: it fails one task with exactly that message, it leaves the other tasks' results intact, and a known
outage is not swallowed by it.
"""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from tracex.agents import context as ctxmod
from tracex.agents import profiles as prof
from tracex.agents import runtime as rt
from tracex.agents.tasks import AgentTask, EvidenceItem, evidence_ref
from tracex.core.model_contracts import GenerationResponse
from tracex.infrastructure.secrets.store import UnclassifiedStoreFault
from tracex.modules.reviews import status as pub

PROFILES = prof.load_profiles()
SRC = PROFILES["AGT-001"]
OK = json.dumps({"disposition": "abstain"})
FIXED = "This task couldn't complete because of an internal error."


def _item() -> EvidenceItem:
    loc = {"path": "app.js", "start_line": 3, "end_line": 3}
    return EvidenceItem(evidence_ref("WK-001", "r", loc), "rule_match", "r", "WK-001", "CAP-1", loc, {})


def _task(task_id: str = "t1") -> AgentTask:
    return AgentTask(task_id, "AGT-001", (_item(),), (), 3, 5000)


def _ctx(task: AgentTask) -> ctxmod.BuiltContext:
    return ctxmod.BuiltContext("CTX", (ctxmod.Span("app.js", 1, 5),), tuple(task.refs), (), False)


def _resp(content: str | None, status: str = "completed", error: object | None = None,
          fallback: object | None = None) -> GenerationResponse:
    return GenerationResponse(provider="f", model="m", content=content, status=status, duration_seconds=0.0,
                              error=error, fallback=fallback, model_calls=1, charged_tokens=10)


def _row(outcome: rt.TaskOutcome) -> SimpleNamespace:
    return SimpleNamespace(state=outcome.state, reason=outcome.reason, updated_at=None, created_at=None,
                           profile_version="AGT-001")


def _run(task: AgentTask, gen) -> rt.TaskOutcome:
    return asyncio.run(rt.run_task(SRC, task, _ctx(task), "", rt.RunModel("f", "m"), gen))


def test_other_tasks_in_the_same_review_finish_with_their_results_intact() -> None:
    async def gen_fault(request, rid, cancel):
        raise UnclassifiedStoreFault("the credential read failed in a way nothing classified")

    async def gen_ok(request, rid, cancel):
        return _resp(OK)

    failed = _run(_task("t1"), gen_fault)
    finished = _run(_task("t2"), gen_ok)

    assert failed.state == "failed"
    assert finished.state == "completed"
    assert finished.specialist is not None and finished.specialist.disposition == "abstain"
    assert finished.reason is None


def test_the_failed_task_is_marked_failed_with_exactly_the_fixed_message() -> None:
    async def gen_fault(request, rid, cancel):
        raise UnclassifiedStoreFault("the credential read failed in a way nothing classified")

    out = _run(_task(), gen_fault)
    view = pub.unit_view("AGT-001", [_row(out)])

    assert out.state == "failed" and out.reason == rt.R_INTERNAL
    assert view["state"] == "failed"
    assert view["reason_code"] == "internal_error"  # no new public code: the same code as before
    assert view["message"] == FIXED
    assert pub.REASON_MESSAGES["internal_error"] != FIXED  # the whole-review sentence keeps its own use
    assert "stopped" not in view["message"] and "retry" not in view["message"].lower()
    assert "credential" not in view["message"].lower()


def test_the_branch_is_narrow_and_no_other_fault_is_relabelled() -> None:
    """The catch is this one internal fault and nothing else, so no unrelated failure is turned into an internal one."""
    async def gen_other_fault(request, rid, cancel):
        raise RuntimeError("a fault that has nothing to do with the secret store")

    with pytest.raises(RuntimeError):
        _run(_task(), gen_other_fault)

    async def gen_validation_fault(request, rid, cancel):
        raise ValueError("not a credential read")

    with pytest.raises(ValueError):
        _run(_task(), gen_validation_fault)
