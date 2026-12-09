"""D3/D4/D5: the seam the running application supplies, so a real scan dispatches model work.

Until this module existed the model layer was reachable only from tests: the worker passed ``specialists=None``, so
every real scan skipped the specialist stage with ``model_not_configured``, and D3's shared budget, D4's fallback and
D5's specialist and reviewer work never ran outside a test. The seam was the missing wire, and this is it:

* **The connection is the run's own.** It was pinned when the scan was created (``review_runs.model_connection_id``)
  and is read back here; nothing in this module chooses a provider, and a run that pinned nothing gets no seam.
* **Every call goes through the review's one budget.** ``generate_for`` hands the gateway the ``ReviewBudget`` the
  pipeline restored from durable usage, so the call and token ceilings (D3) bind a real scan exactly as they bind the
  tests, across attempts and across processes.
* **Every call is recorded under the agent that made it.** The usage sink is scoped to the ``agent_runs`` row of the
  attempt, which is the row a resumed attempt restores the budget from (D6). The gateway takes the sink per call
  rather than per gateway, because one worker runs several agents through one gateway.
* **A connection that cannot be used answers, it does not raise.** A connection revoked since the scan was created,
  one the provider rejected, or a key that is gone are all answered by the gateway with a typed error; the unit
  records it and the review finishes with the deterministic findings standing (D4). Only a fault in our own code
  propagates.

The two types a caller supplies (``SpecialistSeam``, and ``SeamRefused`` for a budget request above the limits) are
defined here, next to the builder that fills them, so the orchestration side and ``backend/src/tracex/engine/analysis.py`` name
one seam. ``analysis`` re-exports both names for the callers that already use them.

The seam carries no key. ``secret_ref`` is resolved by the gateway at dispatch and protected in the log scrubber while
the request is in flight, so a seam can be built, logged and asserted on without the secret being near it.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Any
from uuid import UUID

from sqlalchemy import Engine, text

from tracex.core.limits import Limits
from tracex.intelligence.agents.runtime import GenerateFn, RunModel
from tracex.intelligence.models.budget import ReviewBudget
from tracex.intelligence.models.contracts import GenerationRequest, GenerationResponse
from tracex.intelligence.models.gateway import ModelConnection, ModelGateway
from tracex.modules.model_connections import selection
from tracex.modules.model_connections.usage import ModelUsageWriter, UsageScope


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

    generate_for: Callable[[UUID, ReviewBudget], GenerateFn]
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


def build_seam(engine: Engine, gateway: ModelGateway, connection: ModelConnection, *, project_id: Any, run_id: Any,
               share_code: bool = False, share_code_source: Callable[[], bool] | None = None) -> SpecialistSeam:
    """The seam for one run, from the connection it pinned and the run the calls belong to.

    ``share_code`` is the account's code-sharing choice, read by the caller from the account row: the context builder
    sends no source at all unless it is true, and a scan created before the setting existed reads as false.
    ``share_code_source`` is the live form of the same choice: when it is given, the task loop asks it before each
    task's context is built, so the setting turned off mid-scan stops source for the tasks that have not started.
    """

    def generate_for(agent_run_id: UUID, budget: ReviewBudget) -> GenerateFn:
        """One agent's dispatch: the review's budget, this attempt's usage row, the run's own connection."""
        sink = ModelUsageWriter(engine, UsageScope(project_id, run_id, agent_run_id))

        async def generate(request: GenerationRequest, request_id: UUID,
                           cancelled: asyncio.Event | None = None) -> GenerationResponse:
            return await gateway.generate(connection, request, budget, request_id, cancelled, usage_sink=sink)

        return generate

    return SpecialistSeam(generate_for, RunModel(connection.provider, connection.selected_model), share_code=share_code,
                          share_code_source=share_code_source)


def share_code_for_run(engine: Engine, project_id: Any) -> bool:
    """The account's code-sharing choice for the project's owner (D7). False unless the account turned it on.

    Read at dispatch time from the account row, never remembered on the run: a setting turned off takes effect for
    the next call, which is what a privacy control has to do.
    """
    with engine.connect() as c:
        value = c.execute(
            text("SELECT a.share_code_with_models FROM projects p JOIN accounts a ON a.id=p.account_id WHERE p.id=:p"),
            {"p": project_id},
        ).scalar_one_or_none()
    return bool(value)


def seam_for_run(engine: Engine, gateway: ModelGateway, project_id: Any, run_id: Any, *, share_code: bool | None = None
                 ) -> SpecialistSeam | None:
    """The seam a run should dispatch with, or None when the scan pinned no connection.

    The caller is the worker, once per job, before the pipeline starts. A run with no pinned connection is not an
    error: it is the deterministic-only scan, and the pipeline says so in the stage reason.
    """
    connection = selection.pinned_for_run(engine, project_id, run_id)
    if connection is None:
        return None
    if share_code is not None:  # a caller that fixes the choice (tests, a replay) gets exactly that choice
        return build_seam(engine, gateway, connection, project_id=project_id, run_id=run_id, share_code=share_code)
    source = partial(share_code_for_run, engine, project_id)
    return build_seam(engine, gateway, connection, project_id=project_id, run_id=run_id,
                      share_code=_starting_share_code(source), share_code_source=source)


def _starting_share_code(source: Callable[[], bool]) -> bool:
    """The account's choice when it can be read now, and off when it cannot.

    This value is only the seam's starting point: the task loop asks ``sharing_now()`` before each task, and that
    answer is what a call obeys. A settings read that fails at this moment must not fail the run, which has nothing to
    do with code sharing, and the safe answer to "may source be sent?" is no.
    """
    try:
        return bool(source())
    except Exception:  # noqa: BLE001 - a run starts with sharing off whatever went wrong reading the setting
        return False
