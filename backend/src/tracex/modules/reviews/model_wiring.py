"""Turn the model connection a review was started with into the specialist seam the pipeline accepts.

The seams (``SpecialistSeam``, the model units) take a way to call one pinned model. This module is the one place
the running application builds that: it reads which connection the review named, checks that connection is still
the account's current ready one, and returns a seam whose every call goes through the gateway under the review's
shared budget, with usage written to ``model_usage`` under the calling agent run.

A review that named no connection, or whose connection has since been revoked, rotated or failed verification,
gets no seam. The static results stand and the report says model analysis did not run; nothing is retried with
another connection. The gateway repeats the readiness check on every call, so a revocation during a run stops it.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any
from uuid import UUID

from sqlalchemy import Engine, text

from tracex.intelligence.agents.runtime import GenerateFn, RunModel
from tracex.intelligence.models.budget import ReviewBudget
from tracex.intelligence.models.contracts import GenerationRequest, GenerationResponse
from tracex.intelligence.models.gateway import ModelConnection, ModelGateway
from tracex.modules.model_connections.usage import ModelUsageWriter, UsageScope
from tracex.modules.model_connections.verification import is_current_ready
from tracex.modules.reviews.analysis import SpecialistSeam

log = logging.getLogger("tracex.reviews.model_wiring")


def seam_for_run(engine: Engine, gateway: ModelGateway, project_id: UUID, run_id: UUID) -> SpecialistSeam | None:
    with engine.connect() as conn:
        row: Any = conn.execute(
            text("SELECT mc.id, mc.account_id, mc.provider, mc.secret_ref FROM review_runs rr "
                 "JOIN reviews r ON r.project_id=rr.project_id AND r.id=rr.review_id "
                 "JOIN model_connections mc ON mc.id=r.model_connection_id "
                 "WHERE rr.project_id=:p AND rr.id=:r"), {"p": project_id, "r": run_id}).first()
    if row is None:
        return None
    connection = ModelConnection(row.provider, row.secret_ref, "ready", id=row.id, account_id=row.account_id)
    if not is_current_ready(engine, connection):
        log.warning("run %s: its model connection is no longer ready; model analysis is skipped", run_id)
        return None
    if gateway.profile(connection.provider) is None:
        log.warning("run %s: provider is not configured; model analysis is skipped", run_id)
        return None

    def generate_for(agent_run_id: uuid.UUID, budget: ReviewBudget) -> GenerateFn:
        scoped = gateway.with_usage_sink(ModelUsageWriter(engine, UsageScope(project_id, run_id, agent_run_id)))

        async def generate(request: GenerationRequest, request_id: uuid.UUID,
                           cancelled: asyncio.Event | None) -> GenerationResponse:
            return await scoped.generate(connection, request, budget, request_id, cancelled)

        return generate

    return SpecialistSeam(generate_for=generate_for, model=RunModel(connection.provider))
