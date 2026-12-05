"""SEC-010: when the authorization layer cannot answer, the request is denied.

The invariant is "checks fail closed". A session lookup that raises is an authorization outage, not an anonymous
visitor and not an authenticated one: the request must not succeed, no data may come back, and a mutation must leave
nothing behind. These tests make the store itself fail and check all three.
"""
from __future__ import annotations

import pytest
from alembic import command
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from tests.conftest import alembic_config
from tests.helpers import KeyedClient
from tests.test_foundation_units import NOW

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.infrastructure.jobs import leases  # noqa: F401
from tracex.modules.identity import sessions
from tracex.security.session_policy import COOKIE_NAME, csrf_for, hash_token

ORIGIN = "https://localhost"
SECRET = "x" * 40


@pytest.fixture()
def env(fresh_db_url, tmp_path):
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    settings = Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                        secret_store_dir=tmp_path / "sec", object_store_dir=tmp_path / "obj")
    app = create_app(eng, settings, load_limits(), clock=lambda: NOW)

    def login(subject: str):
        with eng.begin() as c:
            acc = c.execute(text("INSERT INTO accounts(email) VALUES (:s || '@x.test') RETURNING id"),
                            {"s": subject}).scalar_one()
            tok = sessions.create_session(c, acc, NOW, 3600)
        client = KeyedClient(app, base_url=ORIGIN)
        client.cookies.set(COOKIE_NAME, tok)
        hdr = {"Origin": ORIGIN, "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(tok))}
        return client, hdr, acc, tok

    yield eng, app, login
    eng.dispose()


def _store_down(monkeypatch):
    def boom(*_a, **_k):
        raise OperationalError("SELECT 1", {}, Exception("session store unavailable"))
    monkeypatch.setattr(sessions, "resolve", boom)


def test_a_read_is_denied_when_the_session_store_fails(env, monkeypatch):
    eng, app, login = env
    c, hdr, acc, tok = login("a")
    assert c.post("/v1/projects", json={"name": "before"}, headers=hdr).status_code == 201
    _store_down(monkeypatch)
    plain = TestClient(app, base_url=ORIGIN, raise_server_exceptions=False)
    plain.cookies.set(COOKIE_NAME, tok)
    r = plain.get("/v1/projects")
    assert r.status_code >= 500  # denied, not served
    assert "before" not in r.text  # and the answer carries no project data


def test_a_mutation_is_denied_and_writes_nothing_when_the_session_store_fails(env, monkeypatch):
    eng, app, login = env
    _, hdr, acc, tok = login("a")
    _store_down(monkeypatch)
    plain = TestClient(app, base_url=ORIGIN, raise_server_exceptions=False)
    plain.cookies.set(COOKIE_NAME, tok)
    r = plain.post("/v1/projects", json={"name": "should-not-exist"}, headers=hdr)
    assert r.status_code >= 500
    with eng.connect() as conn:
        n = conn.execute(text("SELECT count(*) FROM projects WHERE account_id=:a"), {"a": acc}).scalar_one()
    assert n == 0


def test_a_project_read_is_denied_and_returns_no_body_when_the_session_store_fails(env, monkeypatch):
    eng, app, login = env
    c, hdr, acc, tok = login("a")
    pid = c.post("/v1/projects", json={"name": "secret-name"}, headers=hdr).json()["id"]
    _store_down(monkeypatch)
    plain = TestClient(app, base_url=ORIGIN, raise_server_exceptions=False)
    plain.cookies.set(COOKIE_NAME, tok)
    r = plain.get(f"/v1/projects/{pid}")
    assert r.status_code >= 500
    assert "secret-name" not in r.text and pid not in r.text


def test_the_outage_is_denial_and_not_anonymous_access(env, monkeypatch):
    """A failed check must not be read as "no session" and then served by any anonymous path."""
    eng, app, login = env
    c, hdr, _, tok = login("a")
    c.post("/v1/projects", json={"name": "owned"}, headers=hdr)
    _store_down(monkeypatch)
    plain = TestClient(app, base_url=ORIGIN, raise_server_exceptions=False)
    r = plain.get("/v1/projects")  # no cookie at all
    assert r.status_code != 200
    assert "owned" not in r.text
    plain.cookies.set(COOKIE_NAME, tok)
    assert plain.get("/v1/projects").status_code >= 500
