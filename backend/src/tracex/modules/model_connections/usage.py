"""Persist one model_usage row per dispatched provider call so review spend can be audited after the fact.

The table stores token counts, an optional cost and the request reference only: no prompts, no
source code, no credentials. Rows are append-only (immutability trigger, migration 0002). A logical
request that retried writes one row per attempt, so the rows of a review add up to the budget's
charged tokens and their count matches the calls the budget counted.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import Engine

from tracex.infrastructure.database.schema import model_usage
from tracex.intelligence.models.gateway import ModelUsageRecord


@dataclass(frozen=True)
class UsageScope:
    """The run one agent's model calls belong to."""

    project_id: UUID
    run_id: UUID
    agent_run_id: UUID


class ModelUsageWriter:
    """A gateway usage sink that writes each call to ``model_usage`` under one agent run."""

    def __init__(self, engine: Engine, scope: UsageScope) -> None:
        self.engine = engine
        self.scope = scope

    def __call__(self, record: ModelUsageRecord) -> None:
        with self.engine.begin() as conn:
            conn.execute(model_usage.insert().values(
                project_id=self.scope.project_id,
                run_id=self.scope.run_id,
                agent_run_id=self.scope.agent_run_id,
                # The columns are NOT NULL: a call that produced no reported usage records 0/0.
                tokens_in=record.input_tokens or 0,
                tokens_out=record.output_tokens or 0,
                # What the review was charged for this call, which is the reservation when the outcome is
                # unknown, so the stored rows add up to the budget rather than to reported usage alone.
                charged_tokens=record.charged_tokens,
                cost=record.cost,
                provider_request_ref=str(record.request_id),
            ))
