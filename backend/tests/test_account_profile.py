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
    assert r.json() == {"id": account_id, "name": "Rana Ismaiel", "email": "rana@example.test", "avatar_url": None}


def test_a_name_is_never_blank_when_sign_up_did_not_ask_for_one(signed_in) -> None:
    _app, as_account = signed_in
    client, _account_id = as_account("rana@example.test")
    assert client.get("/v1/account").json()["name"] == "rana"


def test_the_account_needs_a_session(signed_in) -> None:
    app, _as_account = signed_in
    r = KeyedClient(app, base_url=ORIGIN).get("/v1/account")
    assert r.status_code == 401
    assert r.json()["code"] == "unauthenticated"
