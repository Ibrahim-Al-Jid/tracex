"""D5: a scan created through the API pins the account's connection (or none).

The selection module is tested on its own; this is the wire between it and the run row, through the real route, the
account lock and the idempotency record.
"""

from __future__ import annotations

from sqlalchemy import text
from tests.test_api_flow import env, setup_project, zip_bytes  # noqa: F401  (fixtures used as arguments)

from tracex.agents.models.gateway import ModelGateway
from tracex.agents.models.selector import ProviderProfile
from tracex.core.errors import Unavailable
from tracex.core.model_contracts import ModelProfile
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


def _pin_model(monkeypatch, profile=None) -> ModelProfile:
    """Script the connection's catalogue, so a test that names a model does not call a provider."""
    profile = profile or ModelProfile(max_output_tokens=1024, timeout_seconds=21)

    async def catalogue(_gateway, _connection):
        return {"gpt-example": profile}

    monkeypatch.setattr(ModelGateway, "catalogue", catalogue)
    return profile


def _pinned(engine, project_id):
    with engine.begin() as c:
        return c.execute(text("SELECT model_connection_id FROM review_runs WHERE project_id=:p"),
                         {"p": project_id}).scalar_one()


def test_a_scan_pins_the_connection_it_names_and_only_that(env, monkeypatch):  # noqa: ANN001, F811
    eng, _, login = env
    cl, h = login("a")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    connection_id = _ready_connection(eng, pid)
    _pin_model(monkeypatch)
    r = cl.post(f"/v1/projects/{pid}/scans",
                json={"asset_id": aid, "model_connection_id": str(connection_id), "model_id": "gpt-example"},
                headers={**h, "Idempotency-Key": "key-r16-named"})
    assert r.status_code == 202
    assert _pinned(eng, pid) == connection_id


def test_a_connection_without_a_model_is_refused_before_anything_is_written(env, monkeypatch):  # noqa: ANN001, F811
    """TX-006: the scan the caller asked for was not the scan they got.

    A connection with no model used to fall through to the deterministic-only scan: no model call, no error, and a
    report that never mentions the analysis they asked for. The model is the caller's choice, so the request is
    refused, and refused before a review row exists.
    """
    eng, _, login = env
    cl, h = login("no-model")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"5"}))
    connection_id = _ready_connection(eng, pid)
    _pin_model(monkeypatch)
    r = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid, "model_connection_id": str(connection_id)},
                headers={**h, "Idempotency-Key": "key-r16-no-model"})
    assert r.status_code == 422
    assert "model" in r.json()["message"].lower()
    with eng.begin() as c:
        assert c.execute(text("SELECT count(*) FROM review_runs WHERE project_id=:p"), {"p": pid}).scalar_one() == 0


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


def test_a_catalogue_outage_pins_the_model_the_caller_named_from_the_pinned_profile(env, monkeypatch):  # noqa: ANN001, F811
    """TX-032: a provider that would not answer its model list stopped the scan from being created at all.

    The list is not the choice. When the model the caller named is one this deployment pins for the provider, the scan
    is created with that model and the run records that the choice came from the pinned profile rather than from the
    provider's list. Nothing else changes hands: a name the pinned profile does not know is refused, not substituted.
    """
    eng, _, login = env
    cl, h = login("outage")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"6"}))
    connection_id = _ready_connection(eng, pid)
    profile = ModelProfile(max_output_tokens=1024, timeout_seconds=21)

    async def outage(_gateway, _connection):
        raise Unavailable("The provider model list could not be read.")

    monkeypatch.setattr(ModelGateway, "catalogue", outage)
    monkeypatch.setattr(ModelGateway, "profile", lambda _gateway, provider: ProviderProfile(models={"gpt-example": profile}))
    url = f"/v1/projects/{pid}/scans"
    body = {"asset_id": aid, "model_connection_id": str(connection_id), "model_id": "gpt-example"}
    created = cl.post(url, json=body, headers={**h, "Idempotency-Key": "key-r16-outage-1"})
    assert created.status_code == 202, created.text
    with eng.connect() as conn:
        chosen = conn.execute(text("SELECT selected_model FROM review_runs WHERE project_id=:p"), {"p": pid}).scalar_one()
    assert chosen["id"] == "gpt-example" and chosen["provenance"] == "pinned-from-profile"
    # A model the pinned profile does not know is a 503 with a reason, never a model chosen for the caller.
    unknown = cl.post(url, json={**body, "model_id": "not-pinned"}, headers={**h, "Idempotency-Key": "r16-outage-0002"})
    assert unknown.status_code == 503
    assert "model" in unknown.json()["message"].lower()


def test_a_model_named_without_a_connection_is_refused(env):  # noqa: ANN001, F811
    """The other half of TX-006: a model is a choice inside a connection, so a model on its own names nothing."""
    eng, _, login = env
    cl, h = login("model-only")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"4"}))
    r = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid, "model_id": "gpt-example"},
                headers={**h, "Idempotency-Key": "r16-model-only-1"})
    assert r.status_code == 422
    assert "connection" in r.json()["message"].lower()
    with eng.begin() as c:
        assert c.execute(text("SELECT count(*) FROM review_runs WHERE project_id=:p"), {"p": pid}).scalar_one() == 0


def test_a_scan_that_names_no_connection_uses_none_even_when_the_account_has_a_ready_one(env):  # noqa: ANN001, F811
    eng, _, login = env
    cl, h = login("opt")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"9"}))
    _ready_connection(eng, pid)
    assert cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers=h).status_code == 202
    assert _pinned(eng, pid) is None


def test_a_refused_connection_stores_nothing_and_the_key_is_a_different_request_for_another_connection(env, monkeypatch):  # noqa: ANN001, F811, E501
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

    _pin_model(monkeypatch)

    def post(connection_id, key):
        return cl.post(f"/v1/projects/{pid}/scans",
                       json={"asset_id": aid, "model_connection_id": str(connection_id), "model_id": "gpt-example"},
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


def test_a_replayed_scan_request_pins_the_same_connection_and_creates_no_second_run(env, monkeypatch):  # noqa: ANN001, F811
    eng, _, login = env
    cl, h = login("c")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"3"}))
    connection_id = _ready_connection(eng, pid)
    key = {"Idempotency-Key": "key-r16-0001"}
    _pin_model(monkeypatch)
    body = {"asset_id": aid, "model_connection_id": str(connection_id), "model_id": "gpt-example"}
    first = cl.post(f"/v1/projects/{pid}/scans", json=body, headers={**h, **key})
    replay = cl.post(f"/v1/projects/{pid}/scans", json=body, headers={**h, **key})
    assert first.status_code == replay.status_code == 202
    assert replay.headers["Idempotency-Replayed"] == "true"
    with eng.begin() as c:
        runs = c.execute(text("SELECT count(*) FROM review_runs WHERE project_id=:p"), {"p": pid}).scalar_one()
    assert runs == 1
    assert _pinned(eng, pid) == connection_id
