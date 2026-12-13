"""GET /v1/account: the one thing a screen needs to say who is signed in."""

from __future__ import annotations

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from tests.helpers import KeyedClient
from tests.test_api_flow import ORIGIN, SECRET, env  # noqa: F401
from tests.test_foundation_units import NOW

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.modules.identity import sessions
from tracex.security.session_policy import COOKIE_NAME


@pytest.fixture
def signed_in(env, fresh_db_url, tmp_path):  # noqa: F811
    eng, store, _ = env
    app = create_app(eng, Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                                   secret_store_dir=tmp_path / "sec5"), load_limits(), clock=lambda: NOW, store=store)

    def as_account(email: str, display_name: str | None = None):
        with eng.begin() as c:
            acc = c.execute(text("INSERT INTO accounts(email, display_name) VALUES (:e, :d) RETURNING id"),
                            {"e": email, "d": display_name}).scalar_one()
            token = sessions.create_session(c, acc, NOW, 3600)
        client = KeyedClient(app, base_url=ORIGIN)
        client.cookies.set(COOKIE_NAME, token)
        return client, str(acc)

    return app, as_account


def test_the_account_answers_who_is_signed_in(signed_in) -> None:
    _app, as_account = signed_in
    client, account_id = as_account("rana@example.test", "Rana Ismaiel")
    r = client.get("/v1/account")
    assert r.status_code == 200, r.text
    assert r.json() == {"id": account_id, "name": "Rana Ismaiel", "email": "rana@example.test", "avatar_url": None,
                        "username": None, "default_model": None, "created_at": r.json()["created_at"],
                        "zip_max_compressed_bytes": load_limits().zip_max_compressed_bytes}
    assert r.json()["created_at"]


def test_a_name_is_never_blank_when_sign_up_did_not_ask_for_one(signed_in) -> None:
    _app, as_account = signed_in
    client, _account_id = as_account("rana@example.test")
    assert client.get("/v1/account").json()["name"] == "rana"


def test_the_account_needs_a_session(signed_in) -> None:
    app, _as_account = signed_in
    r = KeyedClient(app, base_url=ORIGIN).get("/v1/account")
    assert r.status_code == 401
    assert r.json()["code"] == "unauthenticated"


def test_username_login_and_account_default_use_the_same_profile(signed_in) -> None:
    app, _as_account = signed_in
    client = KeyedClient(app, base_url=ORIGIN)
    headers = {"Origin": ORIGIN}
    password = "a password for this test"
    body = {"email": "mona@example.test", "username": "Mona_Dev", "display_name": "Mona", "password": password}
    assert client.post("/auth/register", json=body, headers=headers).status_code == 201
    assert client.post("/auth/register", json={**body, "email": "other@example.test"}, headers=headers).status_code == 409
    assert client.post("/auth/login", json={"identifier": "MONA_DEV", "password": password}, headers=headers).status_code == 204
    headers["X-CSRF-Token"] = client.get("/v1/session").json()["csrf_token"]
    edit = client.patch("/v1/account", json={"name": "Mona Hassan", "username": "mona.h"}, headers=headers)
    assert edit.status_code == 200 and edit.json()["username"] == "mona.h"
    connection = client.post("/v1/model-connections", json={"provider": "fake", "api_key": "test-key-123"}, headers=headers)
    assert connection.status_code == 201, connection.text
    cid = connection.json()["id"]
    assert client.post(f"/v1/model-connections/{cid}/verify", headers=headers).json()["status"] == "ready"
    preference = {"connection_id": cid, "model_id": "fake-large"}
    saved = client.put("/v1/account/default-model", json={"preference": preference}, headers=headers)
    assert saved.status_code == 200, saved.text
    assert client.get("/v1/account").json()["default_model"] == preference
    assert client.put("/v1/account/default-model", json={"preference": {**preference, "model_id": "unknown"}},
                      headers=headers).status_code == 422


def test_the_account_serves_the_archive_limit_this_server_enforces(env, fresh_db_url, tmp_path) -> None:  # noqa: F811
    """The intake screen states a size limit, and it must be the one this server refuses over.

    The client held its own copy of 50 MiB, so a deployment configured lower refused an archive the screen had already
    passed and one configured higher refused nothing the screen said it would. The account response is where the screen
    reads the number now, so a server that changes it changes what the screen says.
    """
    eng, store, _ = env
    configured = load_limits().model_copy(update={"zip_max_compressed_bytes": 3 * 1024 * 1024})
    app = create_app(eng, Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                                   secret_store_dir=tmp_path / "sec5"), configured, clock=lambda: NOW, store=store)
    with eng.begin() as c:
        acc = c.execute(text("INSERT INTO accounts(email) VALUES (:e) RETURNING id"), {"e": "rana@example.test"}).scalar_one()
        token = sessions.create_session(c, acc, NOW, 3600)
    client = KeyedClient(app, base_url=ORIGIN)
    client.cookies.set(COOKIE_NAME, token)
    r = client.get("/v1/account")
    assert r.status_code == 200, r.text
    assert r.json()["zip_max_compressed_bytes"] == 3 * 1024 * 1024
