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

    generate_for: Callable[[UUID, BudgetLike], Generate]
    model: ModelRef
    share_code: bool = False
    share_code_source: Callable[[], bool] | None = None
    request_calls: int | None = None
    request_tokens: int | None = None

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
