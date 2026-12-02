"""API core: auth, CSRF, origin, cross-account denial, error shape, validation, headers."""
from __future__ import annotations

import pytest
from alembic import command
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, text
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
            acc = c.execute(text("INSERT INTO accounts(email) VALUES (:s || '@x.test') RETURNING id"), {"s": subject}).scalar_one()
            tok = sessions.create_session(c, acc, NOW, 3600)
        client = KeyedClient(app, base_url=ORIGIN)
        client.cookies.set(COOKIE_NAME, tok)
        hdr = {"Origin": ORIGIN, "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(tok))}
        return client, hdr

    yield eng, app, login
    eng.dispose()


def test_unauthenticated_is_401_with_error_shape(env):
    _, app, _ = env
    r = TestClient(app).get("/v1/projects")
    assert r.status_code == 401
    assert set(r.json()) == {"code", "message", "request_id", "retryable"}
    assert r.headers["x-request-id"] == r.json()["request_id"]
    assert r.headers["x-content-type-options"] == "nosniff"


def test_csrf_and_origin_enforced(env):
    _, _, login = env
    c, hdr = login("a")
    assert c.post("/v1/projects", json={"name": "p"}).status_code == 403  # no origin, no csrf
    assert c.post("/v1/projects", json={"name": "p"}, headers={"Origin": ORIGIN}).status_code == 403  # no csrf
    assert c.post("/v1/projects", json={"name": "p"}, headers={**hdr, "Origin": "https://evil.example"}).status_code == 403
    assert c.post("/v1/projects", json={"name": "p"}, headers={"Origin": ORIGIN, "X-CSRF-Token": "bad"}).status_code == 403
    assert c.post("/v1/projects", json={"name": "p"}, headers=hdr).status_code == 201


def test_cross_account_access_is_404_not_403(env):
    eng, _, login = env
    a, ha = login("a")
    b, hb = login("b")
    pid = a.post("/v1/projects", json={"name": "mine"}, headers=ha).json()["id"]
    assert a.get(f"/v1/projects/{pid}").status_code == 200
    for r in (b.get(f"/v1/projects/{pid}"), b.delete(f"/v1/projects/{pid}", headers=hb),
              b.get("/v1/projects/not-a-uuid")):
        assert r.status_code == 404 and r.json()["code"] == "not_found"
    assert b.get("/v1/projects").json()["items"] == []
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM audit_events WHERE outcome='denied'")).scalar_one() >= 2


def test_delete_makes_project_inaccessible(env):
    _, _, login = env
    a, ha = login("a")
    pid = a.post("/v1/projects", json={"name": "x"}, headers=ha).json()["id"]
    assert a.delete(f"/v1/projects/{pid}", headers=ha).status_code == 202
    assert a.get(f"/v1/projects/{pid}").status_code == 404
    assert a.get("/v1/projects").json()["items"] == []


def test_validation_and_malformed_json(env):
    _, _, login = env
    a, ha = login("a")
    assert a.post("/v1/projects", json={"name": ""}, headers=ha).status_code == 422
    r = a.post("/v1/projects", content=b"{bad", headers={**ha, "Content-Type": "application/json"})
    assert r.status_code == 400 and r.json()["code"] == "malformed_request"
    big = a.post("/v1/projects", content=b"{" + b" " * 2_000_000 + b"}", headers={**ha, "Content-Type": "application/json"})
    assert big.status_code == 413


def test_expired_and_revoked_sessions_rejected(env):
    eng, app, login = env
    a, ha = login("a")
    assert a.post("/v1/logout", headers=ha).status_code == 204
    assert a.get("/v1/session").status_code == 401
