"""D5: a scan created through the API pins the account's connection (or none).

The selection module is tested on its own; this is the wire between it and the run row, through the real route, the
account lock and the idempotency record.
"""

from __future__ import annotations

from sqlalchemy import text
from tests.test_api_flow import env, setup_project, zip_bytes  # noqa: F401  (fixtures used as arguments)

from tracex.intelligence.models.gateway import ModelGateway
from tracex.intelligence.models.selector import ModelProfile
from tracex.modules.model_connections.selection import pinned_for_run


def _ready_connection(engine, project_id) -> object:
    with engine.begin() as c:
        account = c.execute(text("SELECT account_id FROM projects WHERE id=:p"), {"p": project_id}).scalar_one()
        return c.execute(
            text(
                "INSERT INTO model_connections(account_id,provider,secret_ref,status,verified_at) "
                "VALUES (:a,'openai','secret://k','ready',now()) RETURNING id"
            ),
            {"a": account},
        ).scalar_one()


def _pinned(engine, project_id):
    with engine.begin() as c:
        return c.execute(text("SELECT model_connection_id FROM review_runs WHERE project_id=:p"),
                         {"p": project_id}).scalar_one()


def test_a_scan_pins_the_connection_it_names_and_only_that(env):  # noqa: ANN001, F811
    eng, _, login = env
    cl, h = login("a")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    connection_id = _ready_connection(eng, pid)
    r = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid, "model_connection_id": str(connection_id)},
                headers={**h, "Idempotency-Key": "key-r16-named"})
    assert r.status_code == 202
    assert _pinned(eng, pid) == connection_id


def test_selected_provider_model_is_validated_and_pinned_for_worker(env, monkeypatch):  # noqa: F811
    eng, _, login = env
    cl, h = login("pick-model")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    connection_id = _ready_connection(eng, pid)
    profile = ModelProfile(max_output_tokens=1024, timeout_seconds=21)

    async def catalogue(_gateway, connection):
        assert connection.id == connection_id
        return {"gpt-example": profile}

    monkeypatch.setattr(ModelGateway, "catalogue", catalogue)
    url = f"/v1/projects/{pid}/scans"
    body = {"asset_id": aid, "model_connection_id": str(connection_id), "model_id": "not-in-catalogue"}
    assert cl.post(url, json=body, headers=h).status_code == 422
    created = cl.post(url, json={**body, "model_id": "gpt-example"}, headers=h)
    assert created.status_code == 202, created.text
    with eng.connect() as conn:
        run_id = conn.execute(text("SELECT id FROM review_runs WHERE review_id=:id"),
                              {"id": created.json()["scan_id"]}).scalar_one()
    pinned = pinned_for_run(eng, pid, run_id)
    assert pinned is not None and pinned.selected_model == "gpt-example" and pinned.selected_profile == profile


def test_a_scan_that_names_no_connection_uses_none_even_when_the_account_has_a_ready_one(env):  # noqa: ANN001, F811
    eng, _, login = env
    cl, h = login("opt")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"9"}))
    _ready_connection(eng, pid)
    assert cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers=h).status_code == 202
    assert _pinned(eng, pid) is None


def test_a_refused_connection_stores_nothing_and_the_key_is_a_different_request_for_another_connection(env):  # noqa: ANN001, F811
    eng, _, login = env
    cl, h = login("refuse")
    other, ho = login("other")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"8"}))
    opid, _, _, _ = setup_project(other, ho, zip_bytes({"a.js": b"7"}))
    theirs = _ready_connection(eng, opid)
    mine = _ready_connection(eng, pid)
    with eng.begin() as c:
        pending = c.execute(
            text("INSERT INTO model_connections(account_id,provider,secret_ref,status) "
                 "SELECT account_id,'openai','secret://p','pending_verification' FROM projects WHERE id=:p RETURNING id"),
            {"p": pid}).scalar_one()

    def post(connection_id, key):
        return cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid, "model_connection_id": str(connection_id)},
                       headers={**h, "Idempotency-Key": key})

    assert post(theirs, "key-r16-refuse-1").status_code == 404
    assert post("not-an-id", "key-r16-refuse-2").status_code == 404
    refused = post(pending, "key-r16-refuse-3")
    assert refused.status_code == 422 and "not ready" in refused.json()["message"]
    with eng.begin() as c:
        assert c.execute(text("SELECT count(*) FROM reviews WHERE project_id=:p"), {"p": pid}).scalar_one() == 0
    assert post(mine, "key-r16-refuse-4").status_code == 202
    assert cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid},
                   headers={**h, "Idempotency-Key": "key-r16-refuse-4"}).status_code == 409


def test_a_scan_without_a_verified_connection_still_starts_and_pins_nothing(env):  # noqa: ANN001, F811
    """The account has a connection that is not ready: the scan is created, deterministic only, and says so later."""
    eng, _, login = env
    cl, h = login("b")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"2"}))
    with eng.begin() as c:
        account = c.execute(text("SELECT account_id FROM projects WHERE id=:p"), {"p": pid}).scalar_one()
        c.execute(
            text("INSERT INTO model_connections(account_id,provider,secret_ref,status) "
                 "VALUES (:a,'openai','secret://k','pending_verification')"),
            {"a": account},
        )
    assert cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers=h).status_code == 202
    assert _pinned(eng, pid) is None


def test_a_replayed_scan_request_pins_the_same_connection_and_creates_no_second_run(env):  # noqa: ANN001, F811
    eng, _, login = env
    cl, h = login("c")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"3"}))
    connection_id = _ready_connection(eng, pid)
    key = {"Idempotency-Key": "key-r16-0001"}
    body = {"asset_id": aid, "model_connection_id": str(connection_id)}
    first = cl.post(f"/v1/projects/{pid}/scans", json=body, headers={**h, **key})
    replay = cl.post(f"/v1/projects/{pid}/scans", json=body, headers={**h, **key})
    assert first.status_code == replay.status_code == 202
    assert replay.headers["Idempotency-Replayed"] == "true"
    with eng.begin() as c:
        runs = c.execute(text("SELECT count(*) FROM review_runs WHERE project_id=:p"), {"p": pid}).scalar_one()
    assert runs == 1
    assert _pinned(eng, pid) == connection_id
