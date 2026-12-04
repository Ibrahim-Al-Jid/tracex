"""D5: a scan created through the API pins the account's connection (or none).

The selection module is tested on its own; this is the wire between it and the run row, through the real route, the
account lock and the idempotency record.
"""

from __future__ import annotations

from sqlalchemy import text

from tests.test_api_flow import env, setup_project, zip_bytes  # noqa: F401  (fixtures used as arguments)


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


def test_a_scan_pins_the_accounts_ready_connection(env):  # noqa: ANN001
    eng, _, login = env
    cl, h = login("a")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    connection_id = _ready_connection(eng, pid)
    assert cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers=h).status_code == 202
    assert _pinned(eng, pid) == connection_id


def test_a_scan_without_a_verified_connection_still_starts_and_pins_nothing(env):  # noqa: ANN001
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


def test_a_replayed_scan_request_pins_the_same_connection_and_creates_no_second_run(env):  # noqa: ANN001
    eng, _, login = env
    cl, h = login("c")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"3"}))
    connection_id = _ready_connection(eng, pid)
    key = {"Idempotency-Key": "key-r16-0001"}
    first = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers={**h, **key})
    replay = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers={**h, **key})
    assert first.status_code == replay.status_code == 202
    assert replay.headers["Idempotency-Replayed"] == "true"
    with eng.begin() as c:
        runs = c.execute(text("SELECT count(*) FROM review_runs WHERE project_id=:p"), {"p": pid}).scalar_one()
    assert runs == 1
    assert _pinned(eng, pid) == connection_id
