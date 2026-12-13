"""D3: every dispatched model call leaves one model_usage row, so review spend can be audited afterwards."""

from __future__ import annotations

import asyncio
import uuid
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx2
import openai
import pytest
from sqlalchemy import text
from tests.helpers import make_world

from tracex.agents.models.budget import ReviewBudget
from tracex.agents.models.gateway import ModelGateway
from tracex.agents.models.providers import ProviderOutput
from tracex.agents.models.selector import ModelSelector, ProviderProfile
from tracex.core.limits import load_limits
from tracex.core.model_connections import ModelConnection
from tracex.core.model_contracts import GenerationRequest, ModelProfile, Usage
from tracex.infrastructure.database.schema import model_usage
from tracex.modules.model_connections.usage import ModelUsageWriter, UsageScope

CANARY = "synthetic-private-value-654321"
#: The model every request in this file names: the selector no longer picks one for a caller that names none (TX-006).
MODEL = next(iter(ModelSelector.load().profiles["openai"].models))
CONNECTION = ModelConnection("openai", "secret://test", "ready")


def _agent_run(engine, world) -> uuid.UUID:
    """The FK chain model_usage hangs off: project -> run -> stage_run -> agent_run."""
    with engine.begin() as conn:
        stage_run_id = conn.execute(
            text("INSERT INTO stage_runs(project_id,run_id,stage_id) VALUES (:p,:r,'specialist') RETURNING id"),
            {"p": world["project_id"], "r": world["run_id"]},
        ).scalar_one()
        return conn.execute(
            text(
                "INSERT INTO agent_runs(project_id,run_id,stage_run_id,profile_version,budget) "
                "VALUES (:p,:r,:s,'v1','{}'::jsonb) RETURNING id"
            ),
            {"p": world["project_id"], "r": world["run_id"], "s": stage_run_id},
        ).scalar_one()


def _gateway(selector=None, sink=None, **overrides):
    adapter = SimpleNamespace(
        id="openai", remote_token_count=True, verify=AsyncMock(), count_tokens=AsyncMock(return_value=10),
        generate=AsyncMock(return_value=ProviderOutput("answer", Usage(input_tokens=10, output_tokens=5, total_tokens=15))),
    )
    for name, value in overrides.items():
        setattr(adapter, name, value)
    secrets = Mock()
    secrets.get.return_value = CANARY
    return ModelGateway(selector or ModelSelector.load(), secrets, load_limits(), [adapter], usage_sink=sink), adapter


def _request(**overrides):
    return GenerationRequest.model_validate({
        "provider": "openai", "model": MODEL, "messages": [{"role": "user", "content": "review this file"}],
        "max_output_tokens": 16, **overrides,
    })


def _rejection(status: int) -> openai.APIStatusError:
    response = httpx2.Response(status, request=httpx2.Request("POST", "https://api.openai.com/v1/responses"))
    return openai.APIStatusError("rejected", response=response, body={})


def test_one_row_per_call_with_the_call_fields_and_the_request_id(engine) -> None:
    world = make_world(engine)
    scope = UsageScope(world["project_id"], world["run_id"], _agent_run(engine, world))
    model_gateway, adapter = _gateway(sink=ModelUsageWriter(engine, scope))
    adapter.generate.side_effect = [_rejection(401), ProviderOutput("answer", Usage(input_tokens=10, output_tokens=5, total_tokens=15))]
    budget = model_gateway.new_budget()
    failed_id, completed_id = uuid.uuid4(), uuid.uuid4()

    assert asyncio.run(model_gateway.generate(CONNECTION, _request(), budget, failed_id)).error.code == "invalid"
    assert asyncio.run(model_gateway.generate(CONNECTION, _request(), budget, completed_id)).status == "completed"

    with engine.connect() as conn:
        rows = conn.execute(model_usage.select().order_by(model_usage.c.created_at)).all()
    assert len(rows) == 2
    failed, completed = rows
    assert (failed.tokens_in, failed.tokens_out, failed.cost) == (0, 0, None)
    # The row says what was called and how it ended, not only what it cost.
    assert (failed.provider, failed.model) == ("openai", "gpt-5.4-mini")
    assert (failed.status, failed.error_code) == ("error", "invalid")
    assert failed.duration_ms >= 0
    assert failed.request_id == str(failed_id)
    assert (completed.tokens_in, completed.tokens_out) == (10, 5)
    assert (completed.status, completed.error_code) == ("completed", None)
    assert completed.request_id == str(completed_id)
    assert completed.run_id == world["run_id"] and completed.agent_run_id == scope.agent_run_id
    assert CANARY not in str(rows)


def test_recorded_cost_follows_the_configured_prices(engine) -> None:
    world = make_world(engine)
    scope = UsageScope(world["project_id"], world["run_id"], _agent_run(engine, world))
    selector = ModelSelector({"openai": ProviderProfile(models={"gpt-5.4-mini": ModelProfile(
        max_output_tokens=2048, timeout_seconds=30, allow_temperature=False,
        input_cost_per_million_tokens=Decimal("0.15"), output_cost_per_million_tokens=Decimal("0.60"),
    )})})
    model_gateway, adapter = _gateway(
        selector=selector, sink=ModelUsageWriter(engine, scope), count_tokens=AsyncMock(return_value=1_000_000),
        generate=AsyncMock(return_value=ProviderOutput(
            "answer", Usage(input_tokens=1_000_000, output_tokens=1_000, total_tokens=1_001_000),
        )),
    )
    budget = ReviewBudget(12, 24_000_000)  # a million-token call does not fit the default review budget
    result = asyncio.run(model_gateway.generate(CONNECTION, _request(max_output_tokens=2048), budget, uuid.uuid4()))
    assert result.status == "completed"
    with engine.connect() as conn:
        row = conn.execute(model_usage.select()).one()
    assert row.cost == Decimal("0.1506")


def test_unpriced_models_record_no_cost(engine) -> None:
    """A model the catalogue does not price records no cost: NULL means "not priced here", never "free"."""
    world = make_world(engine)
    scope = UsageScope(world["project_id"], world["run_id"], _agent_run(engine, world))
    selector = ModelSelector({"openai": ProviderProfile(models={"gpt-5.4-mini": ModelProfile(
        max_output_tokens=2048, timeout_seconds=30, allow_temperature=False,
    )})})
    model_gateway, _ = _gateway(selector=selector, sink=ModelUsageWriter(engine, scope))
    asyncio.run(model_gateway.generate(CONNECTION, _request(), model_gateway.new_budget(), uuid.uuid4()))
    with engine.connect() as conn:
        assert conn.execute(model_usage.select()).one().cost is None


def test_stored_rows_sum_to_the_budget_charge_including_a_timed_out_attempt(engine) -> None:
    """A timed-out attempt keeps its reservation, and the stored row carries it, so the table reconciles."""
    world = make_world(engine)
    scope = UsageScope(world["project_id"], world["run_id"], _agent_run(engine, world))
    model_gateway, adapter = _gateway(sink=ModelUsageWriter(engine, scope))
    adapter.generate.side_effect = [TimeoutError,
                                    ProviderOutput("answer", Usage(input_tokens=10, output_tokens=5, total_tokens=15))]
    budget = model_gateway.new_budget()
    result = asyncio.run(model_gateway.generate(CONNECTION, _request(), budget, uuid.uuid4()))
    assert result.status == "completed"
    with engine.connect() as conn:
        rows = conn.execute(model_usage.select().order_by(model_usage.c.created_at)).all()
    assert len(rows) == 2
    timed_out, answered = rows
    # The unknown outcome reported no usage, but the 26-token reservation it kept is stored with it.
    assert (timed_out.tokens_in, timed_out.tokens_out, timed_out.charged_tokens) == (0, 0, 26)
    assert (timed_out.status, timed_out.error_code) == ("error", "timeout")
    assert (answered.tokens_in, answered.tokens_out, answered.charged_tokens) == (10, 5, 15)
    assert sum(row.charged_tokens for row in rows) == budget.usage.charged_tokens == 41
    assert len(rows) == budget.usage.calls
    assert result.charged_tokens == 41


def test_migration_0012_refuses_a_table_with_rows_and_leaves_them_untouched(fresh_db_url):
    from alembic import command
    from sqlalchemy import create_engine

    from conftest import alembic_config

    cfg = alembic_config(fresh_db_url)
    command.upgrade(cfg, "0011")
    engine = create_engine(fresh_db_url, future=True)
    world = make_world(engine)
    agent_run_id = _agent_run(engine, world)
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO model_usage(project_id,run_id,agent_run_id,tokens_in,tokens_out) VALUES (:p,:r,:a,1,2)"),
            {"p": world["project_id"], "r": world["run_id"], "a": agent_run_id},
        )
    with pytest.raises(RuntimeError, match="empty model_usage"):
        command.upgrade(cfg, "0012")
    with engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM model_usage")).scalar_one() == 1
        columns = {row[0] for row in conn.execute(text(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'model_usage'"))}
        assert "provider_request_ref" in columns and "provider" not in columns
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0011"
    engine.dispose()
