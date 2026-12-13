"""D3/D4/D5: the seam the worker builds, and what one dispatch through it does.

These are the properties the wiring has to hold, tested against the real gateway, the real shared budget and the real
usage table: the call goes out on the run's own connection, the review's budget is what it charges, the row lands under
the agent that made the call, a connection that cannot be used is answered instead of raised, and a provider outage
arrives as the marked fallback D4 defines.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

import httpx
from sqlalchemy import Engine, text

from helpers import make_world
from tracex.agents.models.budget import SharedReviewBudget
from tracex.agents.models.gateway import ModelGateway
from tracex.agents.models.providers import ProviderInput, ProviderOutput
from tracex.agents.models.selector import ModelSelector, ProviderProfile
from tracex.bootstrap import model_seam as seam
from tracex.core.limits import load_limits
from tracex.core.model_connections import ModelConnection
from tracex.core.model_contracts import GenerationRequest, Message, ModelProfile, Usage
from tracex.modules.reviews import stages as stage_rows

LIMITS = load_limits()


class Scripted:
    """A provider that answers with fixed text, counts its calls and can be made to fail like a real one."""

    id = "scripted"
    remote_token_count = True

    def __init__(self, *, content: str = "{\"candidates\": []}", fail: Exception | None = None) -> None:
        self.content = content
        self.fail = fail
        self.calls = 0

    async def verify(self, key: str, model: str, timeout: float) -> None:
        return None

    async def count_tokens(self, key: str, payload: ProviderInput, timeout: float) -> int:
        return 10

    async def generate(self, key: str, payload: ProviderInput, timeout: float) -> ProviderOutput:
        self.calls += 1
        if self.fail is not None:
            raise self.fail
        return ProviderOutput(self.content, Usage(input_tokens=10, output_tokens=4, total_tokens=14))


class Keys:
    def get(self, ref: str) -> str:
        return "sk-test-key-0123456789"

    def put(self, value: str) -> str:
        return "secret://test"

    def delete(self, ref: str) -> None:
        return None


def _gateway(provider: Scripted) -> ModelGateway:
    selector = ModelSelector({"scripted": ProviderProfile(models={"m": ModelProfile(max_output_tokens=64, timeout_seconds=5)})})
    return ModelGateway(selector, Keys(), LIMITS, [provider])


def _request() -> GenerationRequest:
    return GenerationRequest(provider="scripted", model="m", messages=(Message(role="user", content="judge this"),))


def _agent_row(engine: Engine, world: dict[str, Any]) -> uuid.UUID:
    with engine.begin() as c:
        stage_rows.queue(c, world["project_id"], world["run_id"])
        stage_id = c.execute(
            text("SELECT id FROM stage_runs WHERE project_id=:p AND run_id=:r AND stage_id='static_analysis'"),
            {"p": world["project_id"], "r": world["run_id"]},
        ).scalar_one()
        return c.execute(
            text(
                "INSERT INTO agent_runs(project_id,run_id,stage_run_id,profile_version,budget,state,agent_id,task_key,"
                "unit_id,attempt) VALUES (:p,:r,:s,'v1','{}'::jsonb,'running','AGT-001','task','d5:AGT-001',1) "
                "RETURNING id"
            ),
            {"p": world["project_id"], "r": world["run_id"], "s": stage_id},
        ).scalar_one()


def _pin(engine: Engine, world: dict[str, Any], status: str = "ready", model: str | None = "scripted-1") -> uuid.UUID:
    """Give the run a connection, and by default the model the caller chose for it.

    ``model=None`` is the run that pinned a connection and no model, which is what a scan created before TX-006 could
    leave behind: there is no model to call, and the worker must not pick one.
    """
    with engine.begin() as c:
        connection_id = c.execute(
            text(
                "INSERT INTO model_connections(account_id,provider,secret_ref,status,verified_at) "
                "VALUES (:a,'scripted','secret://k',:s,now()) RETURNING id"
            ),
            {"a": world["account_id"], "s": status},
        ).scalar_one()
        chosen = None if model is None else json.dumps(
            {"id": model, "profile": ModelProfile(max_output_tokens=1024, timeout_seconds=21).model_dump(mode="json")})
        c.execute(text("UPDATE review_runs SET model_connection_id=:c, selected_model=CAST(:m AS jsonb) WHERE id=:r"),
                  {"c": connection_id, "r": world["run_id"], "m": chosen})
    return connection_id


def test_a_run_with_no_selected_model_gets_no_seam_and_makes_no_call(engine: Engine) -> None:
    """TX-006: a connection with no chosen model used to get a seam, and the gateway chose a model for it.

    The run then sent a request on a model the caller never picked. There is no such call now: the run is the
    deterministic-only run, and the stage reason says no model was configured.
    """
    world = make_world(engine)
    _pin(engine, world, model=None)
    provider = Scripted()
    assert seam.seam_for_run(engine, _gateway(provider), world["project_id"], world["run_id"]) is None
    assert provider.calls == 0


def _budget(engine: Engine, world: dict[str, Any]) -> SharedReviewBudget:
    return SharedReviewBudget(engine, world["project_id"], world["run_id"], 1,
                              LIMITS.model_calls_per_review, LIMITS.total_tokens_per_review)


def test_a_dispatch_goes_out_on_the_runs_connection_and_charges_the_review(engine: Engine) -> None:
    world = make_world(engine)
    agent_run_id = _agent_row(engine, world)
    _pin(engine, world)
    provider = Scripted()
    budget = _budget(engine, world)
    built = seam.seam_for_run(engine, _gateway(provider), world["project_id"], world["run_id"])
    assert built is not None and built.model.provider == "scripted"

    response = asyncio.run(built.generate_for(agent_run_id, budget)(_request(), uuid.uuid4(), None))

    assert response.status == "completed"
    assert provider.calls == 1
    assert budget.usage.calls == 1
    with engine.begin() as c:
        row = c.execute(
            text("SELECT agent_run_id, provider, model, status, charged_tokens FROM model_usage WHERE run_id=:r"),
            {"r": world["run_id"]},
        ).one()
    assert row.agent_run_id == agent_run_id  # the row a resumed attempt restores the budget from
    assert (row.provider, row.model, row.status) == ("scripted", "m", "completed")
    assert row.charged_tokens == 14


def test_a_run_that_pinned_no_connection_gets_no_seam(engine: Engine) -> None:
    world = make_world(engine)
    assert seam.seam_for_run(engine, _gateway(Scripted()), world["project_id"], world["run_id"]) is None


def test_a_connection_that_cannot_be_used_is_answered_not_raised(engine: Engine) -> None:
    """A connection revoked before the run: the gateway answers connection_not_ready and no call goes out."""
    world = make_world(engine)
    agent_run_id = _agent_row(engine, world)
    _pin(engine, world, status="revoked")
    provider = Scripted()
    budget = _budget(engine, world)
    built = seam.seam_for_run(engine, _gateway(provider), world["project_id"], world["run_id"])
    assert built is not None

    response = asyncio.run(built.generate_for(agent_run_id, budget)(_request(), uuid.uuid4(), None))

    assert response.status == "error" and response.error is not None
    assert response.error.code == "connection_not_ready"
    assert response.fallback is None  # definitive, not an outage: the static results stand, nothing is degraded
    assert provider.calls == 0
    assert budget.usage.calls == 0


def test_a_provider_outage_arrives_as_the_marked_fallback(engine: Engine) -> None:
    """D4 through the real seam: an unreachable provider ends the request as an outage carrying its fallback."""
    world = make_world(engine)
    agent_run_id = _agent_row(engine, world)
    _pin(engine, world)
    provider = Scripted(fail=httpx.ConnectError("no route"))
    budget = _budget(engine, world)
    built = seam.seam_for_run(engine, _gateway(provider), world["project_id"], world["run_id"])
    assert built is not None

    response = asyncio.run(built.generate_for(agent_run_id, budget)(_request(), uuid.uuid4(), None))

    assert response.status == "error"
    assert response.error is not None and response.error.code == "unavailable"
    assert response.fallback is not None and response.fallback.degraded is True
    assert response.fallback.reason == "unavailable"
    assert response.fallback.model_calls == response.model_calls == provider.calls


def test_a_seam_sends_no_source_unless_the_account_allows_it(engine: Engine) -> None:
    """The default is the safe one: no source leaves unless the caller passes the account's code-sharing choice."""
    world = make_world(engine)
    _pin(engine, world)
    assert seam.seam_for_run(engine, _gateway(Scripted()), world["project_id"], world["run_id"]).share_code is False  # type: ignore[union-attr]
    connection = ModelConnection("scripted", "secret://k", "ready")
    assert seam.build_seam(engine, _gateway(Scripted()), connection, project_id=world["project_id"],
                           run_id=world["run_id"]).share_code is False
    assert seam.build_seam(engine, _gateway(Scripted()), connection, project_id=world["project_id"],
                           run_id=world["run_id"], share_code=True).share_code is True


def test_the_report_summary_says_what_the_model_layer_did(engine: Engine) -> None:
    """The report's model block comes from the run's own rows: the connection, the models and the review's spend."""
    from tracex.engine.stages.publish import _model_summary

    world = make_world(engine)
    with engine.begin() as c:
        idle = _model_summary(c, world["project_id"], world["run_id"])
    assert idle == {"connection_id": None, "provider": None, "calls": 0, "charged_tokens": 0, "stopped": False,
                    "models": []}
    agent_run_id = _agent_row(engine, world)
    _pin(engine, world)
    budget = _budget(engine, world)
    built = seam.seam_for_run(engine, _gateway(Scripted()), world["project_id"], world["run_id"])
    asyncio.run(built.generate_for(agent_run_id, budget)(_request(), uuid.uuid4(), None))  # type: ignore[union-attr]
    with engine.begin() as c:
        used = _model_summary(c, world["project_id"], world["run_id"])
    assert used["provider"] == "scripted" and used["calls"] == 1 and used["charged_tokens"] == 14
    assert used["models"] == ["m"] and used["stopped"] is False and used["connection_id"]


def test_the_account_choice_governs_whether_source_is_sent(engine: Engine) -> None:
    """D7: the seam reads the account's code-sharing choice; the column's default is no, and off wins again next run."""
    world = make_world(engine)
    _pin(engine, world)
    assert seam.share_code_for_run(engine, world["project_id"]) is False
    with engine.begin() as c:
        c.execute(text("UPDATE accounts SET share_code_with_models=true WHERE id=:a"), {"a": world["account_id"]})
    assert seam.share_code_for_run(engine, world["project_id"]) is True
    built = seam.seam_for_run(engine, _gateway(Scripted()), world["project_id"], world["run_id"])
    assert built is not None and built.share_code is True
    with engine.begin() as c:
        c.execute(text("UPDATE accounts SET share_code_with_models=false WHERE id=:a"), {"a": world["account_id"]})
    assert seam.seam_for_run(engine, _gateway(Scripted()), world["project_id"], world["run_id"]).share_code is False  # type: ignore[union-attr]
