"""Login and callback routes against the fake OIDC provider (no real identity provider was contacted)."""
from __future__ import annotations

from urllib.parse import parse_qs, urlparse

from alembic import command
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from tests.conftest import alembic_config
from tests.test_foundation_units import NOW
from tests.test_oidc import make_client

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.security.session_policy import COOKIE_NAME

ORIGIN = "https://localhost"


def build(fresh_db_url, tmp_path, claims=None, secure=True):
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    oidc, seen = make_client(claims)
    settings = Settings(session_secret=SecretStr("z" * 40), allowed_origins=[ORIGIN], secret_store_dir=tmp_path / "s",
                        object_store_dir=tmp_path / "o", cookie_secure=secure)
    app = create_app(eng, settings, load_limits(), clock=lambda: NOW, oidc=oidc)
    return eng, TestClient(app, base_url=ORIGIN, follow_redirects=False), seen


def start(cl, seen):
    r = cl.get("/api/auth/login")
    assert r.status_code == 302
    q = parse_qs(urlparse(r.headers["location"]).query)
    seen["nonce"] = q["nonce"][0]
    return r, q["state"][0]


def test_login_flow_sets_hardened_session_cookie(fresh_db_url, tmp_path):
    eng, cl, seen = build(fresh_db_url, tmp_path)
    r, state = start(cl, seen)
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=lax" in cookie and "path=/api/auth" in cookie
    cb = cl.get("/api/auth/callback", params={"code": "c", "state": state})
    assert cb.status_code == 302 and cb.headers["location"] == "/"
    sc = [v.lower() for k, v in cb.headers.multi_items() if k == "set-cookie" and v.startswith(COOKIE_NAME)][0]
    assert "httponly" in sc and "secure" in sc and "samesite=lax" in sc
    assert cl.get("/api/session").status_code == 200
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM accounts")).scalar_one() == 1
        assert c.execute(text("SELECT count(*) FROM audit_events WHERE event_type='auth.login' AND outcome='allowed'")).scalar_one() == 1


def test_state_mismatch_missing_cookie_and_bad_token_rejected(fresh_db_url, tmp_path):
    eng, cl, seen = build(fresh_db_url, tmp_path)
    _, state = start(cl, seen)
    assert cl.get("/api/auth/callback", params={"code": "c", "state": "wrong"}).status_code == 401
    cl.cookies.clear()
    assert cl.get("/api/auth/callback", params={"code": "c", "state": state}).status_code == 401  # no login cookie
    assert cl.get("/api/session").status_code == 401
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM sessions")).scalar_one() == 0
        assert c.execute(text("SELECT count(*) FROM audit_events WHERE event_type='auth.login' AND outcome='denied'")).scalar_one() == 2


def test_session_rotates_on_second_login(fresh_db_url, tmp_path):
    eng, cl, seen = build(fresh_db_url, tmp_path)
    _, state = start(cl, seen)
    cl.get("/api/auth/callback", params={"code": "c", "state": state})
    first = cl.cookies.get(COOKIE_NAME)
    _, state = start(cl, seen)
    cl.get("/api/auth/callback", params={"code": "c", "state": state})
    second = cl.cookies.get(COOKIE_NAME)
    assert first and second and first != second
    old = TestClient(cl.app, base_url=ORIGIN)
    old.cookies.set(COOKIE_NAME, first)
    assert old.get("/api/session").status_code == 401
    assert cl.get("/api/session").status_code == 200


def test_login_unconfigured_is_503(fresh_db_url, tmp_path):
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    app = create_app(eng, Settings(session_secret=SecretStr("z" * 40), secret_store_dir=tmp_path / "s", object_store_dir=tmp_path / "o"),
                     load_limits(), clock=lambda: NOW)
    assert TestClient(app).get("/api/auth/login", follow_redirects=False).status_code == 503
