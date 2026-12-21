"""Email and password authentication (ADR-015). Delivery of reset tokens is a capturing fake, not a real channel."""
from __future__ import annotations

import logging
from datetime import timedelta
from threading import Thread

import pytest
from alembic import command
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from tests.conftest import alembic_config
from tests.test_foundation_units import NOW

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.modules.identity import passwords
from tracex.security.rate_limit import DEFAULT_RULES, RateLimiter
from tracex.security.session_policy import COOKIE_NAME

ORIGIN = "https://localhost"
H = {"Origin": ORIGIN}
PW = "correct horse battery"
EMAIL = "Ann@Example.test"


class Capture:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    def deliver(self, email: str, token: str) -> None:
        self.sent.append((email, token))


class Clock:
    def __init__(self) -> None:
        self.t = NOW

    def __call__(self):
        return self.t


@pytest.fixture
def env(fresh_db_url, tmp_path):
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url, pool_size=10)
    clock, cap = Clock(), Capture()
    settings = Settings(session_secret=SecretStr("z" * 40), allowed_origins=[ORIGIN], secret_store_dir=tmp_path / "s",
                        object_store_dir=tmp_path / "o", cookie_secure=True)
    rules = {**DEFAULT_RULES, "login": (1000, 0.01), "register": (1000, 0.01), "password_reset": (1000, 0.01)}
    app = create_app(eng, settings, load_limits(), clock=clock, limiter=RateLimiter(rules), reset_delivery=cap)
    cl = TestClient(app, base_url=ORIGIN)
    yield eng, cl, clock, cap, app
    eng.dispose()


def reg(cl, email=EMAIL, pw=PW, headers=H):
    return cl.post("/auth/register", json={"email": email, "password": pw}, headers=headers)


def login(cl, email=EMAIL, pw=PW, headers=H):
    return cl.post("/auth/login", json={"email": email, "password": pw}, headers=headers)


def test_register_hashes_with_argon2id_and_normalises_email(env):
    eng, cl, *_ = env
    assert reg(cl).status_code == 201
    with eng.connect() as c:
        row = c.execute(text("SELECT email,password_hash FROM accounts")).one()
    assert row.email == "ann@example.test" and row.password_hash.startswith("$argon2id$") and PW not in row.password_hash


@pytest.mark.parametrize("email,pw,code", [("nope", PW, "invalid_email"), ("a@b.test", "short", "weak_password"),
                                           # 129 characters is past the configured maximum, so it is refused by the
                                           # field rather than by the policy: an invalid field, not a weak password
                                           # (IMP-41).
                                           ("a@b.test", "x" * 129, "unprocessable")])
def test_register_validation(env, email, pw, code):
    _, cl, *_ = env
    r = reg(cl, email, pw)
    assert r.status_code == 422 and r.json()["code"] == code and pw not in r.text


def test_duplicate_registration_conflicts_case_insensitively(env):
    _, cl, *_ = env
    assert reg(cl).status_code == 201
    r = reg(cl, "ANN@example.test")
    assert r.status_code == 409 and r.json()["code"] == "email_taken"


def test_concurrent_duplicate_registration_creates_one_account(env):
    eng, cl, *_ = env
    codes: list[int] = []
    ts = [Thread(target=lambda: codes.append(reg(cl, "race@example.test").status_code)) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(codes) == [201] + [409] * 5
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM accounts")).scalar_one() == 1


def test_login_sets_hardened_cookie_and_session_works(env):
    _, cl, *_ = env
    reg(cl)
    r = login(cl)
    assert r.status_code == 204
    sc = r.headers["set-cookie"].lower()
    assert sc.startswith(COOKIE_NAME) and "httponly" in sc and "secure" in sc and "samesite=lax" in sc
    s = cl.get("/v1/session")
    assert s.status_code == 200 and s.json()["csrf_token"]
    assert cl.post("/v1/logout", headers=H).status_code == 403  # CSRF still enforced after login
    assert cl.post("/v1/logout", headers={**H, "X-CSRF-Token": s.json()["csrf_token"]}).status_code == 204
    assert cl.get("/v1/session").status_code == 401


def test_register_signs_the_account_in_so_sign_up_is_one_call(env):
    """TX-097: registering made the account, and the client then called sign-in for the cookie.

    When that second call failed - a rate limit, a database that hiccuped, a password the person retyped - the account
    existed and the person could not enter it, and pressing Create account again answered that the email was taken.
    The session is made with the account now, in the same transaction, and the response is the shape it was.
    """
    _, cl, *_ = env
    r = reg(cl)
    assert r.status_code == 201
    sc = r.headers["set-cookie"].lower()
    assert sc.startswith(COOKIE_NAME) and "httponly" in sc and "secure" in sc and "samesite=lax" in sc
    s = cl.get("/v1/session")
    assert s.status_code == 200, "registering did not sign the account in"
    assert s.json()["account_id"] == r.json()["account_id"] and s.json()["csrf_token"]


def test_wrong_password_and_unknown_email_look_identical(env):
    _, cl, *_ = env
    reg(cl)
    cl.cookies.clear()  # registering signs the account in; what this case is about is that a failed sign-in leaves none
    a, b = login(cl, pw="wrong password here"), login(cl, email="ghost@example.test")
    assert a.status_code == b.status_code == 401
    assert {k: v for k, v in a.json().items() if k != "request_id"} == {k: v for k, v in b.json().items() if k != "request_id"}
    assert cl.get("/v1/session").status_code == 401


def test_lockout_after_threshold_blocks_correct_password_then_expires(env):
    eng, cl, clock, *_ = env
    reg(cl)
    for _ in range(5):
        assert login(cl, pw="wrong password here").status_code == 401
    locked = login(cl)  # correct password, still refused, same generic answer
    assert locked.status_code == 401 and "incorrect" in locked.json()["message"]
    with eng.connect() as c:
        assert c.execute(text("SELECT locked_until IS NOT NULL FROM accounts")).scalar_one()
        assert c.execute(text("SELECT count(*) FROM audit_events WHERE event_type='auth.lockout'")).scalar_one() == 1
    clock.t = NOW + timedelta(seconds=15 * 60 + 1)
    assert login(cl).status_code == 204


def test_success_resets_failure_counter(env):
    eng, cl, *_ = env
    reg(cl)
    for _ in range(4):
        login(cl, pw="wrong password here")
    assert login(cl).status_code == 204
    for _ in range(4):
        login(cl, pw="wrong password here")
    assert login(cl).status_code == 204  # 4 + 4 failures never reach 5 in a row


def test_unknown_email_is_never_locked_or_recorded(env):
    eng, cl, *_ = env
    for _ in range(8):
        assert login(cl, email="ghost@example.test").status_code == 401
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM accounts")).scalar_one() == 0


def test_session_rotates_on_login_and_old_session_dies(env):
    _, cl, *_ = env
    reg(cl)
    login(cl)
    first = cl.cookies.get(COOKIE_NAME)
    login(cl)
    second = cl.cookies.get(COOKIE_NAME)
    assert first and second and first != second
    old = TestClient(cl.app, base_url=ORIGIN)
    old.cookies.set(COOKIE_NAME, first)
    assert old.get("/v1/session").status_code == 401
    assert cl.get("/v1/session").status_code == 200


def test_disabled_account_cannot_log_in(env):
    eng, cl, *_ = env
    reg(cl)
    with eng.begin() as c:
        c.execute(text("UPDATE accounts SET status='disabled'"))
    assert login(cl).status_code == 401


@pytest.mark.parametrize("path,body", [
    ("/auth/register", {"email": "o@example.test", "password": PW}),
    ("/auth/login", {"email": EMAIL, "password": PW}),
    ("/auth/password-reset/request", {"email": EMAIL}),
    ("/auth/password-reset/confirm", {"token": "t", "new_password": PW}),
])
def test_pre_session_posts_require_allowed_origin(env, path, body):
    eng, cl, *_ = env
    assert cl.post(path, json=body).status_code == 403
    assert cl.post(path, json=body, headers={"Origin": "https://evil.test"}).status_code == 403
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM accounts")).scalar_one() == 0


def test_login_is_rate_limited(fresh_db_url, tmp_path):
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    settings = Settings(session_secret=SecretStr("z" * 40), allowed_origins=[ORIGIN], secret_store_dir=tmp_path / "s",
                        object_store_dir=tmp_path / "o")
    cl = TestClient(create_app(eng, settings, load_limits(), clock=lambda: NOW), base_url=ORIGIN)
    codes = [login(cl, email="x@example.test").status_code for _ in range(12)]
    assert 429 in codes


# --- password reset -------------------------------------------------------------------------------
def request_reset(cl, email=EMAIL):
    return cl.post("/auth/password-reset/request", json={"email": email}, headers=H)


def confirm(cl, token, pw="a brand new password"):
    return cl.post("/auth/password-reset/confirm", json={"token": token, "new_password": pw}, headers=H)


def test_reset_request_is_identical_for_known_and_unknown_and_delivers_only_for_known(env):
    _, cl, _, cap, _ = env
    reg(cl)
    a, b = request_reset(cl), request_reset(cl, "ghost@example.test")
    assert a.status_code == b.status_code == 202 and a.json() == b.json()
    assert [e for e, _ in cap.sent] == ["ann@example.test"]
    assert cap.sent[0][1] not in a.text


def test_reset_delivery_runs_after_the_response_has_gone(env):
    """A known address must not answer later than an unknown one: the delivery is a round trip to a mail server."""
    eng, cl, clock, _, app = env
    events: list[str] = []

    class Slow:
        def deliver(self, email: str, token: str) -> None:
            events.append("deliver")

    reg(cl)
    probe = create_app(eng, Settings(session_secret=SecretStr("z" * 40), allowed_origins=[ORIGIN]), load_limits(),
                       clock=clock, reset_delivery=Slow())

    async def spy(scope, receive, send):
        async def mark(message):
            if message["type"] == "http.response.body" and not message.get("more_body"):
                events.append("response")
            await send(message)

        await probe(scope, receive, mark)

    assert request_reset(TestClient(spy, base_url=ORIGIN)).status_code == 202
    assert events == ["response", "deliver"]
    events.clear()
    assert request_reset(TestClient(spy, base_url=ORIGIN), "ghost@example.test").status_code == 202
    assert events == ["response"]


def test_reset_flow_sets_password_revokes_sessions_clears_lock_and_token_is_single_use(env):
    eng, cl, _, cap, _ = env
    reg(cl)
    login(cl)
    old_cookie = cl.cookies.get(COOKIE_NAME)
    for _ in range(5):
        login(TestClient(cl.app, base_url=ORIGIN), pw="wrong password here")
    request_reset(cl)
    token = cap.sent[-1][1]
    assert confirm(cl, token).status_code == 204
    other = TestClient(cl.app, base_url=ORIGIN)
    other.cookies.set(COOKIE_NAME, old_cookie)
    assert other.get("/v1/session").status_code == 401  # every session revoked
    assert login(TestClient(cl.app, base_url=ORIGIN), pw=PW).status_code == 401  # old password dead
    assert login(TestClient(cl.app, base_url=ORIGIN), pw="a brand new password").status_code == 204  # lock cleared
    r = confirm(cl, token, "yet another password!")
    assert r.status_code == 400 and r.json()["code"] == "invalid_reset_token"  # single use


def test_reset_token_expires_and_wrong_token_rejected(env):
    _, cl, clock, cap, _ = env
    reg(cl)
    request_reset(cl)
    assert confirm(cl, "not-the-token").status_code == 400
    clock.t = NOW + timedelta(minutes=31)
    assert confirm(cl, cap.sent[-1][1]).status_code == 400
    assert login(cl).status_code == 204  # password unchanged


def test_new_reset_request_invalidates_older_token(env):
    _, cl, _, cap, _ = env
    reg(cl)
    request_reset(cl)
    request_reset(cl)
    first, second = cap.sent[0][1], cap.sent[1][1]
    assert confirm(cl, first).status_code == 400
    assert confirm(cl, second).status_code == 204


def test_reset_rejects_weak_new_password_without_burning_nothing_valid(env):
    _, cl, _, cap, _ = env
    reg(cl)
    request_reset(cl)
    assert confirm(cl, cap.sent[-1][1], "short").status_code == 422
    assert confirm(cl, cap.sent[-1][1]).status_code == 204  # weak attempt did not consume the token


def test_concurrent_reset_confirm_succeeds_once(env):
    _, cl, _, cap, _ = env
    reg(cl)
    request_reset(cl)
    token, codes = cap.sent[-1][1], []
    ts = [Thread(target=lambda: codes.append(confirm(cl, token).status_code)) for _ in range(5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(codes) == [204] + [400] * 4


def test_token_and_password_never_logged_stored_or_audited(env, caplog):
    eng, cl, _, cap, _ = env
    caplog.set_level(logging.DEBUG)
    reg(cl)
    login(cl, pw="wrong password here")
    request_reset(cl)
    token = cap.sent[-1][1]
    confirm(cl, token, "a brand new password")
    with eng.connect() as c:
        rows = [c.execute(text(q)).all() for q in ("SELECT * FROM audit_events", "SELECT * FROM password_reset_tokens")]
        dump = str(rows)
    for secret in (token, PW, "a brand new password", "wrong password here"):
        assert secret not in caplog.text and secret not in dump


def test_delivery_failure_does_not_change_response_or_leak(env, caplog):
    eng, cl, *_ = env

    class Boom:
        def deliver(self, email, token):
            raise RuntimeError(token)

    reg(cl)
    app = create_app(eng, Settings(session_secret=SecretStr("z" * 40), allowed_origins=[ORIGIN]), load_limits(), clock=lambda: NOW,
                     reset_delivery=Boom())
    r = TestClient(app, base_url=ORIGIN).post("/auth/password-reset/request", json={"email": EMAIL}, headers=H)
    assert r.status_code == 202
    assert "RuntimeError" not in caplog.text


def test_password_helpers():
    h = passwords.hash_password(PW)
    assert passwords.verify_password(h, PW) and not passwords.verify_password(h, "nope") and not passwords.verify_password(None, PW)
    assert not passwords.verify_password("garbage", PW)


def test_development_without_smtp_logs_a_working_token(fresh_db_url, tmp_path, caplog):
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    settings = Settings(session_secret=SecretStr("z" * 40), allowed_origins=[ORIGIN], secret_store_dir=tmp_path / "s",
                        object_store_dir=tmp_path / "o", environment="development", dev_log_reset_token=True)
    cl = TestClient(create_app(eng, settings, load_limits(), clock=lambda: NOW), base_url=ORIGIN)
    reg(cl)
    caplog.set_level(logging.DEBUG)
    assert request_reset(cl).status_code == 202
    logged = [r.getMessage() for r in caplog.records if "reset token" in r.getMessage()]
    assert logged
    token = logged[0].rsplit(": ", 1)[1]  # the logged token really completes a reset
    assert confirm(cl, token).status_code == 204
    eng.dispose()


@pytest.mark.parametrize("environment", ["production", "staging", ""])
def test_other_environments_refuse_to_start_without_a_delivery_channel(fresh_db_url, tmp_path, environment):
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    settings = Settings(session_secret=SecretStr("z" * 40), allowed_origins=[ORIGIN], secret_store_dir=tmp_path / "s",
                        object_store_dir=tmp_path / "o", environment=environment)
    with pytest.raises(RuntimeError, match="TRACEX_SMTP_HOST"):
        create_app(eng, settings, load_limits(), clock=lambda: NOW)
    eng.dispose()
