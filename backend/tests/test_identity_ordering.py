"""The order the identity routes do things in (ADR-015).

These pin two orderings the domain module could quietly lose: a caller over the rate limit is refused before any
password is compared, and a new password the policy refuses never reaches the reset token. Both have a
plausible-looking wrong version that keeps every other auth test green.
"""
from __future__ import annotations

import pytest
from alembic import command
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from tests.conftest import alembic_config
from tests.test_auth_password import ORIGIN, PW, Clock, confirm, login, reg, request_reset

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.modules.identity import passwords, reset
from tracex.security.rate_limit import DEFAULT_RULES, RateLimiter


class Capture:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    def deliver(self, email: str, token: str) -> None:
        self.sent.append((email, token))


@pytest.fixture
def env(fresh_db_url, tmp_path):
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url, pool_size=10)
    clock, cap = Clock(), Capture()
    settings = Settings(session_secret=SecretStr("z" * 40), allowed_origins=[ORIGIN], secret_store_dir=tmp_path / "s",
                        object_store_dir=tmp_path / "o", cookie_secure=True)
    rules = {**DEFAULT_RULES, "login": (1000, 0.01), "register": (1000, 0.01), "password_reset": (1000, 0.01)}
    app = create_app(eng, settings, load_limits(), clock=clock, limiter=RateLimiter(rules), reset_delivery=cap)
    yield eng, TestClient(app, base_url=ORIGIN), cap
    eng.dispose()


def test_a_login_over_the_rate_limit_never_compares_a_password(fresh_db_url, tmp_path, monkeypatch):
    """The limiter answers before the password is looked at, so a refused attempt spends no lockout slot either."""
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    clock = Clock()
    settings = Settings(session_secret=SecretStr("z" * 40), allowed_origins=[ORIGIN], secret_store_dir=tmp_path / "s",
                        object_store_dir=tmp_path / "o")
    rules = {**DEFAULT_RULES, "login": (1, 3600.0), "register": (1000, 0.01), "password_reset": (1000, 0.01)}
    cl = TestClient(create_app(eng, settings, load_limits(), clock=clock, limiter=RateLimiter(rules)), base_url=ORIGIN)
    assert reg(cl).status_code == 201

    comparisons: list[str] = []
    real = passwords.verify_password
    monkeypatch.setattr(passwords, "verify_password",
                        lambda *a, **k: comparisons.append("compare") or real(*a, **k))

    assert login(cl, pw="wrong password here").status_code == 401
    assert comparisons == ["compare"]  # the attempt that spent the token did compare a password

    refused = login(cl)  # the correct password, and no budget left to try it with
    assert refused.status_code == 429
    assert comparisons == ["compare"]  # the limiter answered before the password was looked at

    with eng.connect() as c:
        row = c.execute(text("SELECT failed_login_count, locked_until FROM accounts")).one()
    assert row.failed_login_count == 1 and row.locked_until is None
    eng.dispose()


def test_a_password_the_policy_refuses_never_reaches_the_reset_token(env, monkeypatch):
    """A refused password does not spend the token, and does not even ask whether the token is good."""
    _, cl, cap = env
    assert reg(cl).status_code == 201
    assert request_reset(cl).status_code == 202
    token = cap.sent[-1][1]

    consumed: list[str] = []
    real = reset.consume
    monkeypatch.setattr(reset, "consume", lambda *a, **k: consumed.append("consume") or real(*a, **k))

    assert confirm(cl, token, "short").status_code == 422
    assert consumed == []  # the policy ran first, so the token was never looked at
    assert confirm(cl, token).status_code == 204  # and it still works afterwards
    assert login(cl, pw=PW).status_code == 401  # the old password is gone
    assert login(cl, pw="a brand new password").status_code == 204
