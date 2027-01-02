"""The seam: the types the agent side and the engine share, and the rule that keeps the agents out of the database.

**The engine writes every row. The agents write none.** The agent side returns typed answers (``ReviewerOutput`` here,
the specialist contracts in ``agents/contracts.py``); the engine decides what is persisted, when and under which lease.
This module imports only the standard library, pydantic and ``tracex.core``, so both sides can import it and neither
has to import the other. It holds no database handle, issues no INSERT or UPDATE, and names no agent, engine or feature
module: what it needs from them it takes as a Protocol (``BudgetLike``, ``Generate``, ``ModelRef``).

What is here:

* ``ReviewerOutput`` and ``PredicateAssessment``, with ``Text``, the bounded and control-character-free string the
  agent contracts are built from. The validation policy reads the reviewer's output, and it sits in the deterministic
  layer, which may not import the agents; the type lives here so it does not have to.
* ``SpecialistSeam`` and ``SeamRefused``: what a caller supplies to turn model analysis on, and the refusal for a
  budget request above the review's limits.

The builder that fills a seam from a run's pinned connection (``build_seam``, ``seam_for_run``, ``share_code_for_run``)
needs the gateway and the connection store, so it is in ``tracex/bootstrap/model_seam.py``, which may import them.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from threading import Lock
from typing import Annotated, Any, Literal, Protocol, Self
from uuid import UUID

from pydantic import AfterValidator, Field, model_validator

from tracex.core.contract import Contract
from tracex.core.limits import Limits
from tracex.core.model_contracts import GenerationRequest, GenerationResponse, StaticFallback

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _clean(value: str) -> str:
    """Model text is shown to people: control characters are refused rather than rewritten."""
    if _CONTROL.search(value):
        raise ValueError("control characters are not allowed")
    return value.strip()


Text = Annotated[str, AfterValidator(_clean)]


class PredicateAssessment(Contract):
    predicate: Text = Field(min_length=1, max_length=200)
    assessment: Literal["pass", "fail", "unknown"]
    note: Text = Field(default="", max_length=300)


class ReviewerOutput(Contract):
    """``reviewer-output-1``: what AGT-003 answers for one candidate."""

    verdict: Literal["supports", "contradicts", "uncertain"]
    predicate_assessments: tuple[PredicateAssessment, ...] = Field(default=(), max_length=8)
    rationale: Text = Field(min_length=3, max_length=800)
    limitations: tuple[Text, ...] = Field(default=(), max_length=5)


class BudgetLike(Protocol):
    """What the seam needs to know about a review's budget: its two ceilings. The engine's budget object satisfies it."""

    @property
    def call_limit(self) -> int: ...

    @property
    def token_limit(self) -> int: ...


class Generate(Protocol):
    """One agent's dispatch: a request, the request's stable id and an optional cancel event, answered by a response.

    The request and the response are typed from :mod:`tracex.core.model_contracts`, which is where they live now that
    both sides need them: core is the one place this module may reach besides the standard library.
    """

    def __call__(self, request: GenerationRequest, request_id: UUID, cancelled: asyncio.Event | None = None,
                 /) -> Awaitable[GenerationResponse]: ...


class ModelRef(Protocol):
    """The provider and model a review pinned."""

    @property
    def provider(self) -> str: ...

    @property
    def model(self) -> str | None: ...


class SeamRefused(Exception):  # noqa: N818 - a refusal, named for what it is
    """The caller asked for more model budget than the review's limits allow."""


class WallClockExceeded(Exception):
    """The review used its whole wall clock (``review_wall_seconds``), so it stops before starting more work.

    A reason code of its own, so a run stopped this way reads as the bound it hit rather than as an internal fault or a
    provider that answered slowly. It is raised at the last moment it can still be true: before a model call is
    dispatched, and after one that ran into the same deadline.
    """

    code = "review_wall_seconds_exceeded"


class WallClock:
    """The review's deadline, shared by whoever knows it and whoever has to respect it.

    The worker builds a seam before the pipeline starts, and the pipeline is what knows when the run started, so the
    deadline is bound here after both exist rather than passed through every constructor. Nothing is bound for a run
    with no start: a clock with no source has no bound, which is what the driver's own ``deadline is None`` means.
    """

    def __init__(self, left: Callable[[], float | None] | None = None) -> None:
        self._left = left

    def bind(self, left: Callable[[], float | None]) -> None:
        """Point the clock at the review's own remaining seconds."""
        self._left = left

    def remaining(self) -> float | None:
        """Seconds left in the review, or None when it has no bound.

        A clock that cannot answer counts as spent: the safe answer to "may I start more work?" is no, and a fault in
        the clock must not buy the run more time.
        """
        source = self._left
        if source is None:
            return None
        try:
            left = source()
        except Exception:  # noqa: BLE001 - a clock that cannot answer has nothing left to give
            return 0.0
        return None if left is None else float(left)


@dataclass(frozen=True)
class SpecialistSeam:
    """What a caller supplies to turn model analysis on: how to call a pinned model.

    The review's budget is not the caller's to set: ``process_job`` builds one ``ReviewBudget`` from
    ``limits.model_calls_per_review`` and ``limits.total_tokens_per_review`` and hands it to ``generate_for``, which
    must dispatch every call through it. ``request_calls`` and ``request_tokens`` can only ask for less: a value
    above the limit is refused with ``SeamRefused`` before any work starts, a lower one lowers the shares.

    ``generate_for`` receives the id of the ``agent_runs`` row a call belongs to, so usage can be recorded under it,
    and the review's budget. The seam never carries a key: the gateway behind ``generate_for`` resolves credentials.
    ``share_code`` is the account's code-sharing choice (``accounts.share_code_with_models``) as it stood when the seam
    was built; it is only the starting value, and callers ask ``sharing_now()`` so a setting turned off mid-run is
    honoured. ``False`` sends no source.
    """

    dispatch: Callable[[UUID, BudgetLike], Generate]
    model: ModelRef
    share_code: bool = False
    share_code_source: Callable[[], bool] | None = None
    request_calls: int | None = None
    request_tokens: int | None = None
    wall_clock: WallClock | None = None

    def generate_for(self, agent_run_id: UUID, budget: BudgetLike) -> Generate:
        """One agent's dispatch, bounded by the review's wall clock when the seam has one.

        Every call goes through here, so the bound cannot be forgotten at a call site: a call that would start after
        the deadline is refused with :class:`WallClockExceeded` instead of being dispatched, and a call the deadline
        ended is reported as the bound rather than as a slow provider. The gateway behind the dispatch is given the
        same remaining time as its own cap, so an answer cannot arrive after the review has stopped either.
        """
        inner = self.dispatch(agent_run_id, budget)
        clock = self.wall_clock

        async def generate(request: GenerationRequest, request_id: UUID,
                           cancelled: asyncio.Event | None = None) -> GenerationResponse:
            left = clock.remaining() if clock is not None else None
            if left is not None and left <= 0:
                raise WallClockExceeded()
            response = await inner(request, request_id, cancelled)
            if (left is not None and clock is not None and response.status == "error" and response.error is not None
                    and response.error.code in ("timeout", "deadline_exceeded")
                    and (clock.remaining() or 0.0) <= 0):
                raise WallClockExceeded()
            return response

        return generate

    def sharing_now(self) -> bool:
        """Whether source may be sent right now: the live source when the seam has one, else the fixed ``share_code``.

        A privacy setting has to mean off the moment it is turned off, so the task loop asks this before it builds each
        task's context and never keeps an answer from earlier in the run. A source that cannot answer counts as off:
        a failure to read the choice never sends source.
        """
        if self.share_code_source is None:
            return self.share_code
        try:
            return bool(self.share_code_source())
        except Exception:  # noqa: BLE001 - the safe answer to "may I send source?" is no, whatever went wrong
            return False

    def totals(self, limits: Limits) -> tuple[int, int]:
        """The call and token totals the shares are cut from: the limits, or less when the caller asked for less."""
        calls, tokens = limits.model_calls_per_review, limits.total_tokens_per_review
        if (self.request_calls is not None and self.request_calls > calls) or (
                self.request_tokens is not None and self.request_tokens > tokens):
            raise SeamRefused("the specialist seam asked for more model budget than the review limits allow")
        return (min(calls, self.request_calls) if self.request_calls is not None else calls,
                min(tokens, self.request_tokens) if self.request_tokens is not None else tokens)

# --------------------------------------------------------------------------------------------------
# The types the agent side and the engine share.
#
# These were defined across six agent modules and imported back by the engine, which is the dependency
# the seam exists to remove. They are data: pydantic contracts, frozen dataclasses and the two reason
# codes both sides compare against. The modules they came from re-export them, so every importer in
# the tree keeps the name it already had.


# from backend/src/tracex/agents/tasks.py
def evidence_ref(weakness_id: str, rule_id: str, locator: Mapping[str, Any]) -> str:
    """A short stable reference for one observation: the only handle a model has on evidence.

    It is derived from the observation itself (weakness, rule and locator), so the same observation has the same
    reference in every run, and a reference the application did not hand out can be recognised and refused.
    """
    body = json.dumps([weakness_id, rule_id, dict(locator)], sort_keys=True, separators=(",", ":"))
    return "E-" + hashlib.sha256(body.encode()).hexdigest()[:12]

@dataclass(frozen=True)
class EvidenceItem:
    """One static observation as a specialist is allowed to see it: no source text, only where and what."""

    ref: str
    kind: str  # rule_match | dependency_advisory | declared_policy | declared_link
    rule_id: str
    #: The weakness this evidence is about, or ``None`` when it is a declaration: a policy version or a link between two
    #: artifact versions is something the owner stated, not a finding about a weakness, and giving it an id would put a
    #: value in a field whose meaning is "which weakness this is". Its own reference carries it instead.
    weakness_id: str | None
    capability_id: str | None
    locator: Mapping[str, Any]
    payload: Mapping[str, Any]

    @property
    def path(self) -> str:
        return str(self.locator["path"])

@dataclass(frozen=True)
class AgentTask:
    """One specialist task, as the Analysis Lead plans it (CTR-020: stable id, typed input references, budget share)."""

    task_id: str
    agent_id: str
    items: tuple[EvidenceItem, ...]
    allowed_capabilities: tuple[str, ...]
    max_calls: int  # this task's share of the review's model calls
    max_tokens: int  # this task's share of the review's token budget

    @property
    def weaknesses(self) -> frozenset[str]:
        """The real weaknesses this task carries: a declaration contributes none, so the set never holds ``None``.

        Everything that reads this set asks a registry about its members, so a declaration in it would be a lookup for a
        weakness that does not exist. A task of declarations alone has an empty set, which is the truth about it.
        """
        return frozenset(i.weakness_id for i in self.items if i.weakness_id is not None)

    @property
    def refs(self) -> tuple[str, ...]:
        return tuple(i.ref for i in self.items)

# from backend/src/tracex/agents/contracts.py
REF_PATTERN = r"^E-[0-9a-f]{12}$"

WEAKNESS_PATTERN = r"^WK-\d{3}$"

Ref = Annotated[str, Field(pattern=REF_PATTERN)]

class SpanLocator(Contract):
    path: str = Field(min_length=1, max_length=500)
    start_line: int = Field(ge=1, le=10_000_000)
    end_line: int = Field(ge=1, le=10_000_000)

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.end_line < self.start_line:
            raise ValueError("end_line is before start_line")
        return self

class AgentCandidate(Contract):
    weakness_id: str = Field(pattern=WEAKNESS_PATTERN)
    claim: Text = Field(min_length=3, max_length=400)
    evidence_refs: tuple[Ref, ...] = Field(min_length=1, max_length=8)
    locator: SpanLocator
    rationale: Text = Field(min_length=3, max_length=800)
    limitations: tuple[Text, ...] = Field(default=(), max_length=5)

class Interpretation(Contract):
    evidence_ref: Ref
    text: Text = Field(min_length=3, max_length=800)
    limitations: tuple[Text, ...] = Field(default=(), max_length=5)

class SpecialistOutput(Contract):
    """``specialist-output-1``: what AGT-001 and AGT-002 answer."""

    disposition: Literal["candidates", "abstain"]
    candidates: tuple[AgentCandidate, ...] = Field(default=(), max_length=20)
    interpretations: tuple[Interpretation, ...] = Field(default=(), max_length=50)
    rationale: Text = Field(default="", max_length=800)
    limitations: tuple[Text, ...] = Field(default=(), max_length=8)

    @model_validator(mode="after")
    def consistent(self) -> Self:
        # An abstention is "I have no candidate to propose", not "I have nothing to say". What the specialist read in
        # the context - that an observation looks real, and what the surrounding lines do not show - is exactly the
        # context the rest of the run attaches to the deterministic findings, so an abstention may carry it. Candidates
        # are still refused: proposing one is the other disposition.
        if self.disposition == "abstain" and self.candidates:
            raise ValueError("an abstention carries no candidates")
        if self.disposition == "candidates" and not (self.candidates or self.interpretations):
            raise ValueError("a disposition of candidates carries at least one candidate or interpretation")
        return self

# from backend/src/tracex/agents/profiles.py
#: What a profile may be given. These are context sections the application assembles and bounds; the model never calls
#: them. Nothing here writes, reaches the network, or runs project code.
READ_FUNCTIONS: frozenset[str] = frozenset({
    "evidence_lookup", "source_span", "rule_lookup", "weakness_lookup", "symbol_lookup", "package_lookup", "advisory_lookup",
})
STOP_REASONS: frozenset[str] = frozenset({"completion", "insufficient_evidence", "deadline", "cancellation", "budget_exhausted"})
OUTPUT_SCHEMAS: frozenset[str] = frozenset({"specialist-output-1", "reviewer-output-1"})


AGENT_ID_PATTERN = r"^AGT-\d{3}$"

class ModelNeeds(Contract):
    structured_output: bool
    max_context_tokens: int = Field(ge=500, le=100_000)
    max_output_tokens: int = Field(ge=64, le=2048)

class Activation(Contract):
    needs: Literal["assigned_observations", "unresolved_candidate"]
    min_observations: int = Field(ge=1)

class ProfileLimits(Contract):
    may_propose_candidates: bool
    max_candidates: int = Field(ge=0, le=20)
    max_interpretations: int = Field(ge=0, le=50)
    context_lines: int = Field(ge=0, le=100)
    max_repair_attempts: int = Field(ge=0, le=1)  # Blueprint 04: one schema-repair attempt, never more

class AgentProfile(Contract):
    id: str = Field(pattern=AGENT_ID_PATTERN)
    key: str = Field(pattern=r"^[a-z][a-z_]*$")
    display_name: str = Field(min_length=3, max_length=60)
    version: str = Field(min_length=1, max_length=20)
    phase: str
    owner: str
    role: Literal["specialist", "reviewer"]
    objective: str = Field(min_length=10)
    input_schema: str
    output_schema: str
    scope: Literal["source_snapshot"]
    owns_tools: tuple[str, ...]
    allowed_reads: tuple[str, ...] = Field(min_length=1)
    model: ModelNeeds
    activation: Activation
    limits: ProfileLimits
    stopping: tuple[str, ...] = Field(min_length=1)
    fallback: str = Field(min_length=5)
    prompt_file: str
    prompt_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    prompt: str = Field(default="", repr=False)

    @model_validator(mode="after")
    def check_profile(self) -> AgentProfile:
        bad = sorted(set(self.allowed_reads) - READ_FUNCTIONS)
        if bad:
            raise ValueError(f"{self.id}: read functions not allowed: {bad}")
        if len(set(self.allowed_reads)) != len(self.allowed_reads):
            raise ValueError(f"{self.id}: duplicate read function")
        if set(self.stopping) - STOP_REASONS:
            raise ValueError(f"{self.id}: unknown stopping reason")
        if self.output_schema not in OUTPUT_SCHEMAS:
            raise ValueError(f"{self.id}: unknown output schema")
        if self.role == "reviewer" and (self.limits.may_propose_candidates or self.owns_tools):
            raise ValueError(f"{self.id}: a reviewer proposes nothing and owns no tool output")
        if not self.limits.may_propose_candidates and self.limits.max_candidates:
            raise ValueError(f"{self.id}: max_candidates set on a profile that may not propose candidates")
        if not self.model.structured_output:
            raise ValueError(f"{self.id}: every profile needs structured output")
        return self

    @property
    def profile_version(self) -> str:
        """What a run records: the profile, its version and the start of the prompt hash it ran with."""
        return f"{self.id}@{self.version}+{self.prompt_sha256[:8]}"

    def reads(self, name: str) -> bool:
        return name in self.allowed_reads

# from backend/src/tracex/agents/models/budget.py
RequestState = Literal["in_flight", "completed", "failed"]

RefusalReason = Literal["stopped", "call_limit", "token_limit", "already_reserved"]

@dataclass(frozen=True)
class BudgetUsage:
    calls: int
    charged_tokens: int
    cost: Decimal | None

@dataclass(frozen=True)
class Reservation:
    """A charged token reservation for one dispatched call.

    ``serial`` identifies the reservation within its budget, so a second ``release`` or ``abandon``
    of the same reservation cannot return a slot or tokens that another in-flight call holds. It is a
    counter in the process-local budget and the ``model_requests`` row id in the shared one.
    """

    tokens: int
    serial: Any = 0

class ReviewBudget:
    def __init__(self, call_limit: int, token_limit: int) -> None:
        self.call_limit = call_limit
        self.token_limit = token_limit
        self._lock = Lock()
        self._calls = 0
        self._serial = 0
        self._open: set[int] = set()
        self._charged = 0
        self._cost = Decimal(0)
        self._costed_calls = 0
        self._stopped = False
        self._requests: dict[UUID, RequestState] = {}

    @property
    def remaining_tokens(self) -> int:
        """How many charged tokens the review can still afford."""
        with self._lock:
            return max(0, self.token_limit - self._charged)

    @property
    def stopped(self) -> bool:
        """True once a call reported more than it reserved, or accounting could not be recorded: no further call is made."""
        with self._lock:
            return self._stopped

    def stop(self) -> None:
        """Hard-stop the review's model spending. A review that cannot trust its accounting does not dispatch again."""
        with self._lock:
            self._stopped = True

    @property
    def exhausted(self) -> bool:
        with self._lock:
            return self._stopped or self._calls >= self.call_limit

    def begin(self, request_id: UUID) -> bool:
        """Register a logical request. False when it is already in flight or completed."""
        with self._lock:
            if self._requests.get(request_id) in {"in_flight", "completed"}:
                return False
            self._requests[request_id] = "in_flight"
            return True

    def complete(self, request_id: UUID) -> None:
        with self._lock:
            self._requests[request_id] = "completed"

    def fail(self, request_id: UUID) -> None:
        with self._lock:
            if self._requests.get(request_id) == "in_flight":
                self._requests[request_id] = "failed"

    def reopen(self, request_id: UUID) -> None:
        """Let a completed request be retried, for an answer its caller never received.

        The charge for the answer stays: the call was made and billed. Only the duplicate guard moves.
        """
        with self._lock:
            if self._requests.get(request_id) == "completed":
                self._requests[request_id] = "failed"

    def reserve(self, tokens: int, request_id: UUID | None = None) -> Reservation | None:
        """Charge one call slot and its token reservation, or refuse when a ceiling is reached."""
        result = self.try_reserve(tokens, request_id)
        return result if isinstance(result, Reservation) else None

    def try_reserve(self, tokens: int, request_id: UUID | None = None) -> Reservation | RefusalReason:
        """Like ``reserve``, but a refusal says why: the review was stopped, the call limit or the token limit.

        ``request_id`` names the logical request the reservation belongs to. This budget keeps its
        reservations in a set and does not need it; :class:`SharedReviewBudget` records the
        reservation on the request's own row, so there it is required.
        """
        with self._lock:
            if self._stopped:
                return "stopped"
            if self._calls >= self.call_limit:
                return "call_limit"
            if self._charged + tokens > self.token_limit:
                return "token_limit"
            self._calls += 1
            self._charged += tokens
            self._serial += 1
            self._open.add(self._serial)
            return Reservation(tokens, self._serial)

    def release(self, reservation: Reservation) -> None:
        """Give back a reservation whose call the provider definitively did not serve."""
        with self._lock:
            if not self._close(reservation):
                return
            self._charged -= reservation.tokens

    def abandon(self, reservation: Reservation) -> None:
        """Give back a reservation for an attempt that never reached the provider at all.

        Unlike ``release``, this also returns the call slot. The call was never dispatched, so it must
        not count against the review's call limit, must not write a usage row and must not be reported
        as a call the review made. A dispatched call keeps its slot even when the provider rejected it.
        """
        with self._lock:
            if not self._close(reservation):
                return
            self._charged -= reservation.tokens
            self._calls -= 1

    def settle(self, reservation: Reservation, reported: int, cost: Decimal | None = None) -> None:
        """Replace a reservation with the usage the provider reported."""
        with self._lock:
            if not self._close(reservation):
                # Already released, abandoned or settled: a second settle must not move the charge, and a
                # settle after an abandon must not take the review below what its other calls hold.
                return
            self._charged += reported - reservation.tokens
            if reported > reservation.tokens:
                self._stopped = True
            if cost is not None:
                self._cost += cost
                self._costed_calls += 1

    def _close(self, reservation: Reservation) -> bool:
        """Mark a reservation finished; False when it was already released, abandoned or settled."""
        if reservation.serial not in self._open:
            return False
        self._open.discard(reservation.serial)
        return True

    def resume_dispatches(self) -> bool:
        """Return True if durable reservations already account for this review's dispatches.

        A process-local budget loses its reservations on restart and needs the worker's usage-based seed.
        """
        return False

    def unreserved_dispatches(self) -> int:
        """How many calls an earlier attempt dispatched and left with no usage row.

        A process-local budget keeps no ledger, so it has nothing to report and the worker's usage-based
        seed is the only account there is.
        """
        return 0

    def presume(self, calls: int, tokens: int) -> None:
        """Charge a call an earlier attempt is presumed to have made, additively.

        The worker died before it could record the call. The charge is added to whatever the budget already
        holds, because the account it is added to is the one that survived the crash.
        """
        if calls < 0 or tokens < 0:
            raise ValueError("a presumed charge cannot be negative")
        with self._lock:
            self._calls += calls
            self._charged += tokens

    def restore(self, calls: int, charged_tokens: int, cost: Decimal | None = None, costed_calls: int = 0,
                stopped: bool = False) -> None:
        """Seed the counters from the durable ``model_usage`` rows of earlier attempts of the same review.

        The budget is in memory, so a review resumed under a new lease would otherwise get the full
        limits again and the calls a crashed attempt already dispatched would be spendable twice. The
        worker seeds the new budget from the stored rows before any unit dispatches, so the call and
        token ceilings bind across attempts exactly as they bind within one. Restoring into a budget
        that has already been used is a programming error and raises, because silently merging two
        accountings could only undercount.
        """
        if calls < 0 or charged_tokens < 0 or costed_calls < 0:
            raise ValueError("restored accounting cannot be negative")
        with self._lock:
            if self._calls or self._charged or self._requests or self._open:
                raise RuntimeError("a budget can only be restored before its first request")
            self._calls = calls
            self._charged = charged_tokens
            self._stopped = stopped
            if cost is not None and costed_calls:
                self._cost = cost
                self._costed_calls = costed_calls

    @property
    def usage(self) -> BudgetUsage:
        with self._lock:
            return BudgetUsage(self._calls, self._charged, self._cost if self._costed_calls else None)

# from backend/src/tracex/agents/lead.py
#: The one agent that assesses a declaration. It owns no tool, so it is named here the way the specialist stage names the
#: conditional reviewer, and the plan never reaches it by the tool-owner route.
DECLARED_REVIEWER_ID = "AGT-004"

@dataclass(frozen=True)
class PlannedSkip:
    agent_id: str
    reason: str  # public reason code
    detail: str  # the plan's own words for it, shown in coverage

@dataclass(frozen=True)
class LeadPlan:
    tasks: tuple[AgentTask, ...]
    skips: tuple[PlannedSkip, ...]
    reviewer_calls: int
    reviewer_tokens: int
    #: The policy specialist's own work and its own allocation (P6.3). Kept apart from ``tasks`` on purpose: the shares
    #: above are cut over the tool specialists alone, so a declaration can neither take a share from them nor inherit
    #: their carry-over.
    declared_tasks: tuple[AgentTask, ...] = ()
    declared_calls: int = 0
    declared_tokens: int = 0
    #: The stable references of the declarations the review's policy allocation had no room for. Named so the report can
    #: say exactly what was not relied on; they are never scheduled in part, and nothing else in the body names them.
    not_assessed: tuple[str, ...] = ()

def evidence_item(obs: Mapping[str, Any]) -> EvidenceItem:
    cap = obs.get("capability") or {}
    return EvidenceItem(
        ref=evidence_ref(str(obs["weakness_id"]), str(obs["rule_id"]), obs["locator"]), kind=str(obs.get("kind", "rule_match")),
        rule_id=str(obs["rule_id"]), weakness_id=str(obs["weakness_id"]), capability_id=cap.get("id"),
        locator=dict(obs["locator"]), payload=dict(obs.get("payload") or {}),
    )

@dataclass(frozen=True)
class PolicyBudget:
    """What the policy specialist may spend, read from the review's limits and cut from nobody else's share (P6.3).

    Two values are what one declaration costs - the answer, plus the one schema repair the profile allows - and two are
    the cap for the whole review. The cap decides how many declarations are assessed: a declaration is scheduled whole
    or not at all, so a review can never report a statement it only half looked at. The numbers are the limits' own;
    nothing here picks a figure.
    """

    calls_per_declaration: int
    tokens_per_declaration: int
    calls_per_review: int
    tokens_per_review: int

    @classmethod
    def from_limits(cls, limits: Any) -> PolicyBudget:  # noqa: ANN401 - the limits contract, read for four keys only
        """The allocation as the review's limits state it."""
        return cls(calls_per_declaration=limits.policy_review_calls_per_declaration,
                   tokens_per_declaration=limits.policy_review_tokens_per_declaration,
                   calls_per_review=limits.policy_review_calls_per_review,
                   tokens_per_review=limits.policy_review_tokens_per_review)

    def has_room_for(self, scheduled: int) -> bool:
        """Whether one more declaration fits inside the review's cap, at the full cost of one declaration."""
        return ((scheduled + 1) * self.calls_per_declaration <= self.calls_per_review
                and (scheduled + 1) * self.tokens_per_declaration <= self.tokens_per_review)

@dataclass
class BudgetShares:
    """Deterministic carry-over of unused share. The reviewer inherits what the specialists leave."""

    pool_calls: int
    pool_tokens: int
    tasks_left: int
    reviewer_calls: int
    reviewer_tokens: int
    spent_calls: int = field(default=0)
    spent_tokens: int = field(default=0)

    def next_share(self) -> tuple[int, int]:
        n = max(self.tasks_left, 1)
        return max(self.pool_calls - self.spent_calls, 0) // n, max(self.pool_tokens - self.spent_tokens, 0) // n

    def record(self, calls: int, tokens: int) -> None:
        self.spent_calls += calls
        self.spent_tokens += tokens
        self.tasks_left = max(self.tasks_left - 1, 0)

    def reviewer_pool(self) -> tuple[int, int]:
        # What the specialists overshot their own pool by comes out of the reviewer's reserve, not out of thin air:
        # the pool difference is not clipped at zero before it is added.
        return (max(0, self.reviewer_calls + self.pool_calls - self.spent_calls),
                max(0, self.reviewer_tokens + self.pool_tokens - self.spent_tokens))

# from backend/src/tracex/agents/runtime.py
R_BUDGET = "budget_exhausted"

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


# --------------------------------------------------------------------------------------------------
# The engine's whole reach into the agent side.
#
# Four of the calls the engine makes are work only the agent side can do - it reads the profile tree, plans the tasks,
# builds the context a model is shown and runs the task against the model - and the fifth builds the review budget,
# whose stored form writes rows. None of them can live here: each needs a module this one may not import. So they are
# supplied as calls, the same shape ``SpecialistSeam.dispatch`` already has, and whoever composes the run decides what
# they are: ``tracex.bootstrap.agent_side`` builds the real ones, and a test that composes its own attempt installs its
# own. The engine names the seam and never the package behind it.


@dataclass(frozen=True)
class AgentSide:
    """What the engine asks the agent side for, as calls.

    ``build_context(profile, task, **inputs)`` returns the context a model is shown; ``plan_tasks(run_id, scope,
    profiles, observations, plan, capabilities, **budget)`` returns the plan; ``load_profiles()`` returns the profiles by
    id; ``run_task(profile, task, context, suffix, model, generate, cancelled)`` runs one task and returns its
    :class:`TaskOutcome`; ``budget_for(engine, job, limits)`` returns the review's budget, the stored one in production.
    The signatures are the functions' own: this object carries them, it does not re-state them.
    """

    build_context: Callable[..., Any]
    plan_tasks: Callable[..., Any]
    load_profiles: Callable[..., Any]
    run_task: Callable[..., Awaitable[TaskOutcome]]
    budget_for: Callable[..., ReviewBudget]


#: The side a run uses when its caller supplied none. Installed once, by the composition root: the worker installs the
#: real one at import, and the test suite installs the same one in ``conftest``. It is not a way for the engine to reach
#: the agents - the engine still names only this module - it is how an attempt that says nothing about the agent side
#: keeps behaving as it did before the seam carried it.
_default_side: AgentSide | None = None


def install_agent_side(side: AgentSide) -> None:
    """Make ``side`` the default for attempts that do not carry one."""
    global _default_side
    _default_side = side


def agent_side() -> AgentSide:
    """The installed side, or a refusal that names what is missing rather than an AttributeError later."""
    if _default_side is None:
        raise RuntimeError(
            "no agent side is installed: the composition root installs one (tracex.bootstrap.agent_side), and a test "
            "that composes its own attempt either installs one or passes side= to it")
    return _default_side
