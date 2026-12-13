"""R1.5 close-out: the status route's agents/activity projection, unit_view, and the 0016 backfill.

Every test names the mutation it kills. Rows are inserted directly, so nothing here needs semgrep or osv-scanner."""
from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

from alembic import command
from sqlalchemy import create_engine, text
from tests.test_api_flow import env  # noqa: F401
from tests.test_foundation_units import NOW

from conftest import alembic_config
from helpers import make_world
from tracex.infrastructure.jobs import leases
from tracex.modules.reviews import stages as stage_rows
from tracex.modules.reviews import status as pub


def _row(engine, job, stage_id, *, agent_id=None, unit_id=None, attempt=1, state="completed", reason=None, usage="{}"):
    with engine.begin() as c:
        stage_rows.ensure(c, job.project_id, job.run_id)
        stage = c.execute(text("SELECT id FROM stage_runs WHERE run_id=:r AND stage_id=:s"), {"r": job.run_id, "s": stage_id}).scalar_one()
        c.execute(text("INSERT INTO agent_runs(project_id,run_id,stage_run_id,profile_version,budget,state,reason,usage,agent_id,"
                       "task_key,unit_id,attempt) VALUES (:p,:r,:s,'prof-v1','{}'::jsonb,:st,:re,CAST(:u AS jsonb),:a,:k,:un,:at)"),
                  {"p": job.project_id, "r": job.run_id, "s": stage, "st": state, "re": reason, "u": usage, "a": agent_id,
                   "k": "t" if agent_id else None, "un": unit_id, "at": attempt})


def _claimed(env, key):  # noqa: F811
    from tests.test_api_flow import setup_project, zip_bytes  # noqa: PLC0415

    eng, store, login = env
    a, ha = login("a")
    pid, aid, _, _ = setup_project(a, ha, zip_bytes({"a.js": b"x=1"}))
    sid = a.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers={**ha, "Idempotency-Key": key}).json()["scan_id"]
    with eng.begin() as c:
        job = leases.claim_next(c, "w1", NOW, 60)
    return eng, a, pid, sid, job


def test_status_agents_hold_the_latest_attempt_per_unit_and_never_a_unit_only_row(env):  # noqa: F811
    """Kills `ORDER BY unit_id, attempt DESC` -> `ASC` and removing DISTINCT ON (a retried agent would list twice or show its
    first attempt), and dropping `agent_id IS NOT NULL` (a model unit would appear among the agents)."""
    eng, a, pid, sid, job = _claimed(env, "key-sr-0000001")
    _row(eng, job, "specialist_analysis", agent_id="AGT-001", unit_id="d5:AGT-001", attempt=1, state="failed", reason="model_unavailable")
    _row(eng, job, "specialist_analysis", agent_id="AGT-001", unit_id="d5:AGT-001", attempt=2, state="completed",
         usage='{"model_calls": 1, "charged_tokens": 100}')
    _row(eng, job, "validation", agent_id="AGT-003", unit_id="d5:AGT-003:review", attempt=1, state="completed")
    _row(eng, job, "specialist_analysis", unit_id="source-review", attempt=1, state="completed")
    st = a.get(f"/v1/projects/{pid}/scans/{sid}/status").json()
    assert [(x["agent_id"], x["state"], x["reason_code"], x["model_calls"]) for x in st["agents"]] == [
        ("AGT-001", "completed", None, 1), ("AGT-003", "completed", None, 0)]


def test_status_activity_holds_only_unit_rows_with_their_attempts_and_latest_state(env):  # noqa: F811
    """Kills `activity = []`, dropping `AND agent_id IS NULL` (AGT rows would appear as units), dropping `unit_id IS NOT NULL`
    handling, and unit ordering. A retried unit shows attempts 2 and its newest state."""
    eng, a, pid, sid, job = _claimed(env, "key-sr-0000002")
    _row(eng, job, "specialist_analysis", agent_id="AGT-001", unit_id="d5:AGT-001")
    _row(eng, job, "specialist_analysis", unit_id="source-review", attempt=1, state="failed", reason="model_unavailable")
    _row(eng, job, "specialist_analysis", unit_id="source-review", attempt=2, state="completed")
    _row(eng, job, "specialist_analysis", unit_id="a-unit", attempt=1, state="completed")
    st = a.get(f"/v1/projects/{pid}/scans/{sid}/status").json()
    assert [(x["unit"], x["state"], x["attempts"], x["reason_code"]) for x in st["activity"]] == [
        ("a-unit", "completed", 1, None), ("source-review", "completed", 2, None)]
    assert [x["agent_id"] for x in st["agents"]] == ["AGT-001"]
    assert st["activity"][0]["label"] == "prof-v1" and st["activity"][0]["message"] == "Done."


def test_status_activity_is_empty_without_a_unit_row_and_a_legacy_row_is_not_projected(env):  # noqa: F811
    eng, a, pid, sid, job = _claimed(env, "key-sr-0000003")
    _row(eng, job, "specialist_analysis", agent_id="AGT-001", unit_id="d5:AGT-001")
    with eng.begin() as c:  # a row from before D6: no agent and no unit
        c.execute(text("INSERT INTO agent_runs(project_id,run_id,stage_run_id,profile_version,budget) "
                       "SELECT project_id,run_id,id,'old','{}'::jsonb FROM stage_runs WHERE stage_id='specialist_analysis'"))
    st = a.get(f"/v1/projects/{pid}/scans/{sid}/status").json()
    assert st["activity"] == []
    assert [x["agent_id"] for x in st["agents"]] == ["AGT-001"]


def _att(attempt, state, reason=None, created=None, updated=None):
    t = datetime(2026, 12, 3, 12, attempt, tzinfo=UTC)
    return SimpleNamespace(attempt=attempt, state=state, reason=reason, profile_version="p",
                           created_at=created or t, updated_at=updated or t)


def test_a_cancelled_run_does_not_show_an_agent_still_running(env):  # noqa: F811
    """TX-069: cancel closed the run, the stages and the job, and the agent rows kept saying ``running``.

    Nothing writes those rows after the cancel: the worker's next write for the unit is the one that would have said
    it stopped, and there is no next write once the run is cancelled. So the status a person reads straight after
    cancelling, before any heartbeat, showed a specialist running inside a cancelled scan. The projection settles them
    from the run's own cancel, and the rows on disk stay as the engine wrote them.
    """
    from tests.test_api_flow import setup_project, zip_bytes  # noqa: PLC0415

    eng, _store, login = env
    a, ha = login("c")
    pid, aid, _, _ = setup_project(a, ha, zip_bytes({"a.js": b"x=1"}))
    sid = a.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid},
                 headers={**ha, "Idempotency-Key": "r15-cancel-0001"}).json()["scan_id"]
    with eng.begin() as c:
        job = leases.claim_next(c, "w1", NOW, 60)
    _row(eng, job, "specialist_analysis", agent_id="AGT-001", unit_id="d5:AGT-001", state="running")
    _row(eng, job, "validation", unit_id="d6:reviewer", state="running")
    assert a.post(f"/v1/projects/{pid}/scans/{sid}/cancel", headers=ha).status_code == 202
    body = a.get(f"/v1/projects/{pid}/scans/{sid}/status").json()
    assert body["state"] == "cancelled"
    assert [x["state"] for x in body["agents"]] == ["cancelled"]
    assert [x["state"] for x in body["activity"]] == ["cancelled"]
    assert all(x["ended_at"] for x in body["agents"] + body["activity"])
    with eng.begin() as c:  # the rows themselves are untouched: the engine owns them, the projection reads them
        assert c.execute(text("SELECT state FROM agent_runs WHERE run_id=:r"), {"r": job.run_id}).scalars().all() == \
            ["running", "running"]


def test_unit_view_reports_the_newest_attempt_and_the_count():
    """Kills `latest = rows[-1]` -> `rows[0]`, and `started_at` taken from the newest instead of the first attempt."""
    view = pub.unit_view("u", [_att(1, "failed", "model_unavailable"), _att(2, "completed")])
    assert (view["state"], view["reason_code"], view["attempts"]) == ("completed", None, 2)
    assert view["started_at"].startswith("2026-12-03T12:01") and view["ended_at"].startswith("2026-12-03T12:02")
    again = pub.unit_view("u", [_att(1, "completed"), _att(2, "failed", "model_unavailable")])
    assert (again["state"], again["reason_code"], again["attempts"]) == ("failed", "model_unavailable", 2)


def test_unit_view_of_a_running_unit_has_no_end():
    view = pub.unit_view("u", [_att(1, "running")])
    assert view["state"] == "running" and view["ended_at"] is None


# ---------- the 0016 backfill ----------

def test_0016_gives_every_legacy_agent_row_its_own_unit_and_leaves_a_unit_less_non_agent_row_alone(fresh_db_url):
    """Kills removing the UPDATE in 0016: the CHECK it adds would then fail on the legacy agent rows."""
    cfg = alembic_config(fresh_db_url)
    command.upgrade(cfg, "0015")
    eng = create_engine(fresh_db_url, future=True)
    make_world(eng, with_job=True)
    with eng.begin() as c:
        c.execute(text("INSERT INTO stage_runs(project_id,run_id,stage_id) SELECT project_id,id,'specialist_analysis' FROM review_runs"))
        for agent in ("AGT-001", "AGT-001", None):
            c.execute(text("INSERT INTO agent_runs(project_id,run_id,stage_run_id,profile_version,budget,agent_id) "
                           "SELECT project_id,run_id,id,'v','{}'::jsonb,:a FROM stage_runs"), {"a": agent})
    command.upgrade(cfg, "head")
    with eng.connect() as c:
        rows = c.execute(text("SELECT id, agent_id, unit_id, attempt FROM agent_runs ORDER BY agent_id NULLS LAST")).all()
    agents = [r for r in rows if r.agent_id]
    assert len(agents) == 2 and len({r.unit_id for r in agents}) == 2, "two legacy rows of one agent are two units"
    assert all(r.unit_id == f"d5:legacy:{r.id}" and r.attempt == 1 for r in agents)
    assert [r.unit_id for r in rows if not r.agent_id] == [None]
    eng.dispose()
