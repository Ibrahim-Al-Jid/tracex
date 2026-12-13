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
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated, Literal, Protocol
from uuid import UUID

from pydantic import AfterValidator, Field

from tracex.core.contract import Contract
from tracex.core.limits import Limits
from tracex.core.model_contracts import GenerationRequest, GenerationResponse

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
