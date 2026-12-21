"""Run one specialist or reviewer task against the model gateway and return what survived the gates.

The runtime is the only place model output is read. It never raises for a model problem: every way a task can end is a
``TaskOutcome`` with a public reason code, so the caller keeps the deterministic results and says what did not run.

What it does, in order:
1. builds the request from the profile's prompt and the bounded context (the system message is the profile's prompt and
   nothing from the project; project text only ever sits in the user message, fenced and marked as data);
2. dispatches through the shared ``ReviewBudget`` with a stable request id per attempt, never more than the task's share
   of calls, and never after a cancel;
3. parses the answer as untrusted JSON against the profile's output schema. One schema-repair attempt is allowed inside
   the task's share; the repair message names the failing fields, never the model's own text back to it as an instruction;
4. applies the evidence gate: a reference the application did not hand out, a weakness outside the task's families, a
   locator outside the source that was shown, a locator that does not overlap the evidence it cites, evidence that
   belongs to another weakness, or a candidate that spans two files is dropped and counted;
5. scrubs every string of the answer with the one redactor before anything is stored or shown (model text is untrusted
   output, never trusted prose).

An outage becomes a marked fallback (D4): the task fails with ``model_unavailable`` and the static results stand. A
budget refusal ends the task with ``budget_exhausted``. Neither is retried here: the gateway already retried inside its
deadline, and a cancel is never retried.
"""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from pydantic import ValidationError

from tracex.agents.context import BuiltContext
from tracex.agents.contracts import AgentCandidate, Interpretation, SpecialistOutput
from tracex.agents.profiles import AgentProfile
from tracex.agents.tasks import AgentTask
from tracex.core.model_contracts import GenerationRequest, GenerationResponse, Message, StaticFallback
from tracex.infrastructure.observability.logging import scrub
from tracex.infrastructure.secrets.store import UnclassifiedStoreFault
from tracex.seam import ReviewerOutput

GenerateFn = Callable[[GenerationRequest, uuid.UUID, asyncio.Event | None], Awaitable[GenerationResponse]]
_NS = uuid.UUID("6f1f0d6e-4d0a-5d0e-9d0b-7a5c8c1c5a11")
_FENCED = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)

# Public reason codes this module produces. Each has a fixed customer message in modules/reviews/status.py.
R_UNAVAILABLE = "model_unavailable"
R_REJECTED = "model_rejected"
R_BUDGET = "budget_exhausted"
R_INVALID = "invalid_model_output"
# A task that stopped on a fault of ours rather than on anything the model or the provider did. Not a new public code:
# it is the code this module's caller already stored for an unexplained failure, so a reader's reason_code is unchanged.
R_INTERNAL = "internal_error"

_BUDGET_CODES = {"budget_exceeded"}


@dataclass(frozen=True)
class RunModel:
    """The provider and model a review pinned. The runtime never chooses or changes them."""

    provider: str
    model: str | None = None


@dataclass(frozen=True)
class TaskOutcome:
    state: Literal["completed", "failed", "cancelled"]
    reason: str | None
    coverage: Literal["executed", "failed", "budget_limited"]
    specialist: SpecialistOutput | None = None
    reviewer: ReviewerOutput | None = None
    candidates: tuple[AgentCandidate, ...] = ()
    interpretations: tuple[Interpretation, ...] = ()
    rejected: tuple[str, ...] = ()  # one code per item the evidence gate dropped
    model_calls: int = 0
    charged_tokens: int = 0
    fallback: StaticFallback | None = None
    reviewed_refs: tuple[str, ...] = field(default=())
    attempts: int = 0
    eligible: int = 0  # observations assigned to the task
    shown: int = 0  # observations whose context the builder actually showed the model
    omissions: tuple[tuple[str, str], ...] = ()  # (path, reason) the context builder left out


def parse_json(content: str) -> Any:  # noqa: ANN401
    """Model text as JSON. A single fenced block is accepted; anything else around the JSON is not."""
    text = content.strip()
    m = _FENCED.match(text)
    return json.loads(m.group(1) if m else text)


def scrub_output(parsed: SpecialistOutput | ReviewerOutput) -> SpecialistOutput | ReviewerOutput:
    """Every string in a model answer, scrubbed. Model text is stored and shown only after this."""
    def walk(value: Any) -> Any:  # noqa: ANN401
        if isinstance(value, str):
            return scrub(value)
        if isinstance(value, dict):
            return {k: walk(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [walk(v) for v in value]
        return value
    return type(parsed).model_validate(walk(parsed.model_dump(mode="json")))


def _failure_summary(exc: ValidationError | ValueError) -> str:
    """Names and error kinds only: no input value from the model's answer is repeated back."""
    if isinstance(exc, ValidationError):
        parts = sorted({f"{'.'.join(str(p) for p in e['loc'])}: {e['type']}" for e in exc.errors()})
        return "; ".join(parts[:8]) or "the answer did not match the format"
    return "the answer was not a single JSON object"


def _overlaps(locator: Any, start: int, end: int) -> bool:  # noqa: ANN401
    if "start_line" not in locator:
        return False
    return int(locator["start_line"]) <= end and start <= int(locator["end_line"])


def _gate_specialist(profile: AgentProfile, task: AgentTask, ctx: BuiltContext, out: SpecialistOutput
                     ) -> tuple[tuple[AgentCandidate, ...], tuple[Interpretation, ...], tuple[str, ...]]:
    refs = {i.ref: i for i in task.items}
    shown = set(ctx.included_refs)
    dropped: list[str] = []
    interpretations: list[Interpretation] = []
    for it in out.interpretations:
        if it.evidence_ref not in refs:
            dropped.append("unknown_evidence_ref")
        elif it.evidence_ref not in shown:
            dropped.append("evidence_not_shown")
        elif len(interpretations) >= profile.limits.max_interpretations:
            dropped.append("over_limit")
        else:
            interpretations.append(it)
    candidates: list[AgentCandidate] = []
    for c in out.candidates:
        cited = [refs.get(r) for r in c.evidence_refs]
        if not profile.limits.may_propose_candidates:
            dropped.append("candidates_not_allowed")
        elif any(i is None for i in cited):
            dropped.append("unknown_evidence_ref")
        elif c.weakness_id not in task.weaknesses:
            dropped.append("weakness_outside_task")
        elif {i.path for i in cited if i is not None} != {c.locator.path}:
            dropped.append("locator_file_mismatch")  # one root cause is one file; a claim over two files is not accepted
        elif any(i is not None and i.weakness_id != c.weakness_id for i in cited):
            dropped.append("evidence_weakness_mismatch")  # one weakness's evidence cannot back another weakness
        elif not any(i is not None and _overlaps(i.locator, c.locator.start_line, c.locator.end_line) for i in cited):
            dropped.append("locator_not_on_evidence")  # the claimed lines must touch an observation it cites
        elif not ctx.covers(c.locator.path, c.locator.start_line, c.locator.end_line):
            dropped.append("locator_outside_shown_source")
        elif len(candidates) >= profile.limits.max_candidates:
            dropped.append("over_limit")
        else:
            candidates.append(c)
    return tuple(candidates), tuple(interpretations), tuple(dropped)


def _error_outcome(resp: GenerationResponse, calls: int, tokens: int, attempts: int) -> TaskOutcome:
    code = resp.error.code if resp.error is not None else "provider_error"
    if resp.status == "cancelled":
        return TaskOutcome("cancelled", None, "failed", model_calls=calls, charged_tokens=tokens, attempts=attempts)
    if resp.fallback is not None:
        return TaskOutcome("failed", R_UNAVAILABLE, "failed", model_calls=calls, charged_tokens=tokens,
                           fallback=resp.fallback, attempts=attempts)
    if code in _BUDGET_CODES:
        return TaskOutcome("failed", R_BUDGET, "budget_limited", model_calls=calls, charged_tokens=tokens, attempts=attempts)
    if code == "malformed_response":
        return TaskOutcome("failed", R_INVALID, "failed", model_calls=calls, charged_tokens=tokens, attempts=attempts)
    return TaskOutcome("failed", R_REJECTED, "failed", model_calls=calls, charged_tokens=tokens, attempts=attempts)


async def run_task(profile: AgentProfile, task: AgentTask, ctx: BuiltContext, user_suffix: str, model: RunModel,
                   generate: GenerateFn, cancelled: asyncio.Event | None = None) -> TaskOutcome:
    """Run one task and stamp the outcome with how much of its evidence the model was actually shown (M6)."""
    try:
        outcome = await _run_task(profile, task, ctx, user_suffix, model, generate, cancelled)
    except asyncio.CancelledError:
        raise
    except UnclassifiedStoreFault:
        # The one task-level branch, and it is this narrow on purpose: only a credential read that nothing classified
        # reaches it. Every other failure keeps the path it had, so no other fault is relabelled by this branch.
        # A fault here is ours, not the model's and not the provider's. It stops this task only: the review keeps the
        # results of every other task, so the reader is told one task could not complete rather than that the review
        # was stopped. No retry advice and no credential advice, because neither is true of a fault on our side.
        outcome = TaskOutcome("failed", R_INTERNAL, "failed")
    return replace(outcome, eligible=len(task.items), shown=len(ctx.included_refs),
                   omissions=tuple(sorted({(o.path, o.reason) for o in ctx.omissions})))


async def _run_task(profile: AgentProfile, task: AgentTask, ctx: BuiltContext, user_suffix: str, model: RunModel,
                    generate: GenerateFn, cancelled: asyncio.Event | None = None) -> TaskOutcome:
    """Run one task. ``user_suffix`` is application text appended after the context (the reviewer's candidate summary)."""
    schema = SpecialistOutput if profile.role == "specialist" else ReviewerOutput
    messages = [Message(role="system", content=profile.prompt),
                Message(role="user", content=ctx.text + ("\n\n" + user_suffix if user_suffix else "")
                                             + "\n\nAnswer now with the JSON object only.")]
    calls = tokens = 0
    attempts = 0
    for attempt in range(1 + profile.limits.max_repair_attempts):
        if cancelled is not None and cancelled.is_set():
            return TaskOutcome("cancelled", None, "failed", model_calls=calls, charged_tokens=tokens, attempts=attempts)
        if calls >= task.max_calls or tokens >= task.max_tokens:
            return TaskOutcome("failed", R_BUDGET, "budget_limited", model_calls=calls, charged_tokens=tokens, attempts=attempts)
        request = GenerationRequest(provider=model.provider, model=model.model, messages=tuple(messages),
                                    max_output_tokens=profile.model.max_output_tokens,
                                    metadata={"agent": profile.id, "task": task.task_id})
        attempts += 1
        resp = await generate(request, uuid.uuid5(_NS, f"{task.task_id}|{attempt}"), cancelled)
        calls += resp.model_calls
        tokens += resp.charged_tokens
        if resp.status != "completed":
            return _error_outcome(resp, calls, tokens, attempts)
        try:
            parsed = scrub_output(schema.model_validate(parse_json(resp.content or "")))
        except (ValidationError, ValueError) as exc:
            if attempt < profile.limits.max_repair_attempts:
                messages += [Message(role="assistant", content="(your previous answer was not accepted)"),
                             Message(role="user", content=f"Your answer did not match the format ({_failure_summary(exc)}). "
                                                          "Answer again with the JSON object only.")]
                continue
            return TaskOutcome("failed", R_INVALID, "failed", model_calls=calls, charged_tokens=tokens, attempts=attempts)
        if isinstance(parsed, ReviewerOutput):
            return TaskOutcome("completed", None, "executed", reviewer=parsed, model_calls=calls, charged_tokens=tokens,
                               reviewed_refs=ctx.included_refs, attempts=attempts)
        cands, interps, dropped = _gate_specialist(profile, task, ctx, parsed)
        return TaskOutcome("completed", None, "executed", specialist=parsed, candidates=cands, interpretations=interps,
                           rejected=dropped, model_calls=calls, charged_tokens=tokens, reviewed_refs=ctx.included_refs,
                           attempts=attempts)
    return TaskOutcome("failed", R_INVALID, "failed", model_calls=calls, charged_tokens=tokens, attempts=attempts)
