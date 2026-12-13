"""The builder of the review's model seam: a run's pinned connection becomes the callable the engine dispatches through.

Until this module existed the model layer was reachable only from tests: the worker passed ``specialists=None``, so
every real scan skipped the specialist stage with ``model_not_configured``. The wire is here, and it needs the gateway
and the connection store, which is why it is not in :mod:`tracex.seam` (that module imports neither).

* **The connection is the run's own.** It was pinned when the scan was created (``review_runs.model_connection_id``)
  and is read back here; nothing in this module chooses a provider, and a run that pinned nothing gets no seam.
* **Every call goes through the review's one budget.** ``generate_for`` hands the gateway the budget the engine
  restored from durable usage, so the call and token ceilings bind a real scan exactly as they bind the tests, across
  attempts and across processes.
* **Every call is recorded under the agent that made it.** The usage sink is scoped to the ``agent_runs`` row of the
  attempt, which is the row a resumed attempt restores the budget from. The gateway takes the sink per call rather than
  per gateway, because one worker runs several agents through one gateway.
* **A connection that cannot be used answers, it does not raise.** A connection revoked since the scan was created, one
  the provider rejected, or a key that is gone are answered by the gateway with a typed error; the unit records it and
  the review finishes with the deterministic findings standing. Only a fault in our own code propagates.

The seam carries no key. ``secret_ref`` is resolved by the gateway at dispatch and protected in the log scrubber while
the request is in flight, so a seam can be built, logged and asserted on without the secret being near it.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from functools import partial
from typing import Any
from uuid import UUID

from sqlalchemy import Engine, text

from tracex.agents.models.gateway import ModelGateway
from tracex.agents.runtime import RunModel
from tracex.core.model_connections import ModelConnection
from tracex.core.model_contracts import GenerationRequest, GenerationResponse
from tracex.modules.model_connections import selection
from tracex.modules.model_connections.usage import ModelUsageWriter, UsageScope
from tracex.seam import Generate, SpecialistSeam, WallClock


def build_seam(engine: Engine, gateway: ModelGateway, connection: ModelConnection, *, project_id: Any, run_id: Any,
               share_code: bool = False, share_code_source: Callable[[], bool] | None = None) -> SpecialistSeam:
    """The seam for one run, from the connection it pinned and the run the calls belong to.

    ``share_code`` is the account's code-sharing choice, read by the caller from the account row: the context builder
    sends no source at all unless it is true, and a scan created before the setting existed reads as false.
    ``share_code_source`` is the live form of the same choice: when it is given, the task loop asks it before each
    task's context is built, so the setting turned off mid-scan stops source for the tasks that have not started.
    """

    clock = WallClock()

    def generate_for(agent_run_id: UUID, budget: Any) -> Generate:
        """One agent's dispatch: the review's budget, this attempt's usage row, the run's own connection.

        ``budget`` is the engine's own ``ReviewBudget``, which is what the seam is handed at every call site. The seam
        types the slot as ``BudgetLike`` because it may not import the budget class; this module may, so the concrete
        type is named here where the gateway is called.
        """
        sink = ModelUsageWriter(engine, UsageScope(project_id, run_id, agent_run_id))

        async def generate(request: GenerationRequest, request_id: UUID,
                           cancelled: asyncio.Event | None = None) -> GenerationResponse:
            # The review's wall clock is the nearer bound when it has one: the model's own timeout is how long one
            # answer may take, and this is how long the review has left to be worth answering at all.
            return await gateway.generate(connection, request, budget, request_id, cancelled, usage_sink=sink,
                                          timeout_cap=clock.remaining())

        return generate

    return SpecialistSeam(generate_for, RunModel(connection.provider, connection.selected_model), share_code=share_code,
                          share_code_source=share_code_source, wall_clock=clock)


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
    if connection is None or connection.selected_model is None:
        # A run with no selected model has no model to call. Handing it a seam anyway let the gateway choose from the
        # connection's profile, which is a model the caller never picked, so such a run is the deterministic-only run.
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
