"""D3/D4: the report's model block says what the model layer did, and says nothing when it did nothing.

The publish path is exercised end to end only where Semgrep and bubblewrap are installed, so the block a reader of a
report relies on to tell "no model configured" from "a model ran and spent this" from "the model was unreachable" is
pinned here, against the same rows the publisher reads.
"""

from __future__ import annotations

from sqlalchemy import Engine, text

from helpers import make_world
from tracex.modules.reviews.pipeline import _model_summary


def _connection(engine: Engine, account_id) -> object:
    with engine.begin() as c:
        return c.execute(
            text("INSERT INTO model_connections(account_id,provider,secret_ref,status,verified_at) "
                 "VALUES (:a,'openai','secret://k','ready',now()) RETURNING id"),
            {"a": account_id},
        ).scalar_one()


def test_a_deterministic_run_says_it_had_no_model(engine: Engine) -> None:
    world = make_world(engine)
    with engine.connect() as c:
        summary = _model_summary(c, world["project_id"], world["run_id"])
    assert summary == {"connection_id": None, "provider": None, "calls": 0, "charged_tokens": 0, "stopped": False,
                       "models": []}


def test_a_run_that_dispatched_says_which_connection_and_what_it_spent(engine: Engine) -> None:
    world = make_world(engine)
    connection_id = _connection(engine, world["account_id"])
    with engine.begin() as c:
        c.execute(text("UPDATE review_runs SET model_connection_id=:c WHERE id=:r"),
                  {"c": connection_id, "r": world["run_id"]})
        c.execute(text("INSERT INTO review_budgets(project_id,run_id,call_limit,token_limit,calls,charged_tokens) "
                       "VALUES (:p,:r,12,24000,3,1234)"), {"p": world["project_id"], "r": world["run_id"]})
        stage_run_id = c.execute(
            text("INSERT INTO stage_runs(project_id,run_id,stage_id) VALUES (:p,:r,'specialist') RETURNING id"),
            {"p": world["project_id"], "r": world["run_id"]}).scalar_one()
        agent_run_id = c.execute(
            text("INSERT INTO agent_runs(project_id,run_id,stage_run_id,profile_version,budget) "
                 "VALUES (:p,:r,:s,'v1','{}'::jsonb) RETURNING id"),
            {"p": world["project_id"], "r": world["run_id"], "s": stage_run_id}).scalar_one()
        for model in ("gpt-5-mini", "gpt-5-mini", "gpt-5"):
            c.execute(text("INSERT INTO model_usage(project_id,run_id,agent_run_id,provider,model,request_id,status,"
                           "tokens_in,tokens_out,charged_tokens,duration_ms) VALUES (:p,:r,:a,'openai',:m,"
                           "gen_random_uuid()::text,'completed',10,4,14,5)"),
                      {"p": world["project_id"], "r": world["run_id"], "a": agent_run_id, "m": model})
    with engine.connect() as c:
        summary = _model_summary(c, world["project_id"], world["run_id"])
    assert summary["connection_id"] == str(connection_id)
    assert summary["provider"] == "openai"
    assert (summary["calls"], summary["charged_tokens"], summary["stopped"]) == (3, 1234, False)
    assert summary["models"] == ["gpt-5", "gpt-5-mini"]  # what the provider was asked for, deduplicated and ordered
    # no key, no prompt and no provider text reaches the report
    assert "secret" not in repr(summary) and "sk-" not in repr(summary)
