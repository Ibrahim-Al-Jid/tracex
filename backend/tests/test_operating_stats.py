"""F2: the cross-process operating figures read from persisted rows."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from tests.helpers import make_world

from tracex.infrastructure.observability.stats import collect
from tracex.modules.reviews.stages import REPORT

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


def test_an_empty_database_reports_zeroes_not_errors(engine) -> None:  # type: ignore[no-untyped-def]
    with engine.connect() as c:
        out = collect(c, NOW, first_result_stage=REPORT)
    assert out["queue"] == {"queued": 0, "leased": 0, "oldest_queued_age_seconds": None}
    assert out["stages"] == out["analyzers"] == out["models"] == []
    assert out["not_measured"] == []


def test_stage_analyzer_model_and_queue_figures(engine) -> None:  # type: ignore[no-untyped-def]
    w = make_world(engine, with_job=True)
    p, r = w["project_id"], w["run_id"]
    with engine.begin() as c:
        for i, secs in enumerate((10, 20, 30, 40), start=1):
            run = c.execute(text("INSERT INTO review_runs(project_id,review_id,attempt) VALUES (:p,:rv,:a) RETURNING id"),
                            {"p": p, "rv": w["review_id"], "a": 10 + i}).scalar_one()
            c.execute(text("INSERT INTO stage_runs(project_id,run_id,stage_id,state,started_at,ended_at) "
                           "VALUES (:p,:r,'analysis','completed',:s,:e)"),
                      {"p": p, "r": run, "s": NOW - timedelta(minutes=5), "e": NOW - timedelta(minutes=5) + timedelta(seconds=secs)})
        c.execute(text("INSERT INTO resource_usage(project_id,run_id,task_id,cpu_ms,elapsed_ms,bytes,tool_calls) "
                       "VALUES (:p,:r,'semgrep',1,1500,0,1),(:p,:r,'semgrep',1,2500,0,1)"), {"p": p, "r": r})
    with engine.connect() as c:
        out = collect(c, NOW, first_result_stage=REPORT)
    stage = out["stages"][0]
    assert stage["stage"] == "analysis" and stage["count"] == 4 and stage["p50_seconds"] == 25.0
    assert 38.0 <= stage["p95_seconds"] <= 40.0
    assert out["analyzers"] == [{"task": "semgrep", "count": 2, "tool_calls": 2, "p50_ms": 2000.0, "p95_ms": 2450.0}]
    assert out["queue"]["queued"] == 1 and out["queue"]["oldest_queued_age_seconds"] is not None


def test_rows_older_than_the_window_are_left_out(engine) -> None:  # type: ignore[no-untyped-def]
    w = make_world(engine)
    with engine.begin() as c:
        c.execute(text("INSERT INTO stage_runs(project_id,run_id,stage_id,state,started_at,ended_at) "
                       "VALUES (:p,:r,'analysis','completed',:s,:e)"),
                  {"p": w["project_id"], "r": w["run_id"], "s": NOW - timedelta(days=3),
                   "e": NOW - timedelta(days=3) + timedelta(seconds=5)})
    with engine.connect() as c:
        assert collect(c, NOW, timedelta(hours=24), first_result_stage=REPORT)["stages"] == []
        assert collect(c, NOW, timedelta(days=7), first_result_stage=REPORT)["stages"][0]["count"] == 1


def test_no_identifier_or_content_is_returned(engine) -> None:  # type: ignore[no-untyped-def]
    w = make_world(engine, with_job=True)
    with engine.begin() as c:
        c.execute(text("INSERT INTO stage_runs(project_id,run_id,stage_id,state,started_at,ended_at) "
                       "VALUES (:p,:r,'analysis','completed',:s,:e)"),
                  {"p": w["project_id"], "r": w["run_id"], "s": NOW - timedelta(minutes=1), "e": NOW})
    with engine.connect() as c:
        blob = str(collect(c, NOW, first_result_stage=REPORT))
    for key in ("project_id", "account_id", "run_id", "email"):
        assert str(w.get(key, "x")) not in blob


def test_model_wait_tokens_and_cost(engine) -> None:  # type: ignore[no-untyped-def]
    w = make_world(engine)
    p, r = w["project_id"], w["run_id"]
    with engine.begin() as c:
        st = c.execute(text("INSERT INTO stage_runs(project_id,run_id,stage_id,state) "
                            "VALUES (:p,:r,'specialists','completed') RETURNING id"), {"p": p, "r": r}).scalar_one()
        ag = c.execute(text("INSERT INTO agent_runs(project_id,run_id,stage_run_id,profile_version,budget) "
                            "VALUES (:p,:r,:s,'v1','{}'::jsonb) RETURNING id"), {"p": p, "r": r, "s": st}).scalar_one()
        for ms, cost in ((100, "0.0100"), (300, None)):
            c.execute(text("INSERT INTO model_usage(project_id,run_id,agent_run_id,provider,model,status,tokens_in,tokens_out,"
                           "charged_tokens,cost,duration_ms,request_id) VALUES (:p,:r,:a,'fake','m1','completed',10,5,15,:c,:d,:q)"),
                      {"p": p, "r": r, "a": ag, "c": cost, "d": ms, "q": f"req-{ms}"})
    with engine.connect() as c:
        (m,) = collect(c, datetime.now(UTC), first_result_stage=REPORT)["models"]
    assert (m["provider"], m["model"], m["status"], m["count"]) == ("fake", "m1", "completed", 2)
    assert (m["tokens_in"], m["tokens_out"], m["charged_tokens"]) == (20, 10, 30)
    assert m["cost"] == 0.01  # a call with no price contributes nothing; the total is not invented
    assert m["p50_provider_wait_ms"] == 200.0


def test_time_to_first_usable_result_counts_queue_wait_and_only_published_reports(engine) -> None:  # type: ignore[no-untyped-def]
    w = make_world(engine)
    p, r = w["project_id"], w["run_id"]
    with engine.begin() as c:
        c.execute(text("UPDATE review_runs SET state='completed', created_at=:c, started_at=:c, ended_at=:e WHERE id=:r"),
                  {"r": r, "c": NOW - timedelta(seconds=90), "e": NOW})
        c.execute(text("INSERT INTO stage_runs(project_id,run_id,stage_id,state,started_at,ended_at) "
                       "VALUES (:p,:r,'report','completed',:s,:e)"), {"p": p, "r": r, "s": NOW - timedelta(seconds=1), "e": NOW})
    with engine.connect() as c:
        first = collect(c, NOW, first_result_stage=REPORT)["time_to_first_usable_result"]
        assert first == {"count": 1, "p50_seconds": 90.0, "p95_seconds": 90.0}
    with engine.begin() as c:
        c.execute(text("UPDATE review_runs SET state='failed' WHERE id=:r"), {"r": r})
    with engine.connect() as c:
        assert collect(c, NOW, first_result_stage=REPORT)["time_to_first_usable_result"]["count"] == 0
