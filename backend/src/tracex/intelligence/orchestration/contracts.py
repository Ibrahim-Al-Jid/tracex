"""The contract a caller supplies to turn model analysis on, kept out of the review module that runs it.

``modules/reviews/analysis.py`` runs the specialist stage and owns its bookkeeping. The shape of the seam belongs to
the intelligence layer that dispatches through it, so the orchestration side can name it without importing a review
module, and ``analysis`` re-exports both names for the callers that already use them.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass

from tracex.core.limits import Limits
from tracex.intelligence.agents.runtime import GenerateFn, RunModel
from tracex.intelligence.models.budget import ReviewBudget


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

    generate_for: Callable[[uuid.UUID, ReviewBudget], GenerateFn]
    model: RunModel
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


