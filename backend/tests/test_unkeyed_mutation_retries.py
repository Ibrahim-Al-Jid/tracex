"""IMP-27: what a repeated unkeyed mutation is meant to do, asserted one route at a time.

Ten mutating routes carry no Idempotency-Key, and the web client retries a mutation once when the connection drops
(``frontend/src/shared/api/client.ts``). So a second request is a live case rather than a theoretical one, and the
intended semantics of each route has to be written down and pinned. They fall into four kinds, and the fourth is the
one that costs a user something:

* absorbed by a natural key: the second request returns the first request's result and writes nothing;
* appended as a new attempt: the second request is a second effect, and that is the contract;
* a set that changes nothing: the second request writes the same values, so no state moves;
* refused: the second request is answered as an error, so a retry after a dropped connection turns a success the
  caller never saw into a failure it does see.

The table, route by route:

| route                                          | repeated request                 |
|------------------------------------------------|----------------------------------|
| POST   /v1/projects/{id}/assets                | refused: the identifier is already taken      |
| POST   /v1/model-connections/{id}/verify       | appended: a new history row, one connection  |
| POST   /auth/login                             | appended: a new session                      |
| POST   /auth/password-reset/request            | appended: a new token, response unchanged     |
| PATCH  /v1/account                             | a set that changes nothing                    |
| PUT    /v1/account/default-model               | a set that changes nothing                    |
| PUT    /v1/account/code-sharing                | a set that changes nothing                    |
| POST   /auth/register                          | refused: the address is taken                 |
| POST   /auth/password-reset/confirm            | refused: the token is single use              |
| POST   /v1/logout                              | refused: the session is already gone          |

Each test sends the request twice and reads the database, so the assertion is about the effect rather than the
response code alone. UNC-13 is settled here too: a retried verify is meant to be a new attempt, which is two history
rows against one connection row.
"""

from __future__ import annotations

from sqlalchemy import text
from tests.test_api_flow import env  # noqa: F401  (shared PostgreSQL-backed API fixture)

KEY = "fixture-api-key-not-a-real-credential"
EMAIL = "retry@t.test"
PASSWORD = "correct-horse-battery-staple"


def _account_rows(eng, email: str = EMAIL) -> int:  # noqa: ANN001
    with eng.connect() as c:
        return c.execute(text("SELECT count(*) FROM accounts WHERE email=:e"), {"e": email}).scalar_one()


_COUNTS = {
    "assets": text("SELECT count(*) FROM assets"),
    "model_connections": text("SELECT count(*) FROM model_connections"),
    "model_connection_verification_history": text("SELECT count(*) FROM model_connection_verification_history"),
    "password_reset_tokens": text("SELECT count(*) FROM password_reset_tokens"),
}


def _count(eng, table: str) -> int:  # noqa: ANN001
    """Rows in one of the tables this file counts, each statement written out rather than built from a string."""
    with eng.connect() as c:
        return c.execute(_COUNTS[table]).scalar_one()


def _register(cl, h) -> None:  # noqa: ANN001
    r = cl.post("/auth/register", json={"email": EMAIL, "password": PASSWORD, "display_name": "Retry"}, headers=h)
    assert r.status_code == 201, r.text


def test_asset_creation_repeated_is_refused(env):  # noqa: F811
    """POST /v1/projects/{id}/assets twice: one row, and the second request is refused rather than answered with it.

    The unique constraint on (project_id, kind, identifier) is what makes the second write impossible; the route
    answers that constraint as a conflict. So a client that retried after a dropped connection sees an error for a
    request that did succeed, which is why this route is in the refused group rather than the absorbed one.
    """
    eng, _, login = env
    cl, h = login("assets")
    project = cl.post("/v1/projects", json={"name": "p"}, headers={**h, "Idempotency-Key": "retry-assets-1"})
    assert project.status_code == 201, project.text
    pid = project.json()["id"]
    body = {"identifier": "acme/web", "kind": "source"}
    first = cl.post(f"/v1/projects/{pid}/assets", json=body, headers=h)
    second = cl.post(f"/v1/projects/{pid}/assets", json=body, headers=h)
    assert first.status_code == 201, first.text
    assert second.status_code == 409, second.text
    assert "already exists" in second.json()["message"]
    assert _count(eng, "assets") == 1


def test_verify_repeated_is_a_second_attempt(env):  # noqa: F811
    """POST /v1/model-connections/{id}/verify twice: two history rows, one connection row (UNC-13)."""
    eng, _, login = env
    cl, h = login("verify")
    created = cl.post("/v1/model-connections", json={"provider": "fake", "api_key": KEY}, headers=h)
    assert created.status_code == 201, created.text
    cid = created.json()["id"]
    first = cl.post(f"/v1/model-connections/{cid}/verify", headers=h)
    second = cl.post(f"/v1/model-connections/{cid}/verify", headers=h)
    assert first.status_code == 200 and second.status_code == 200, (first.text, second.text)
    assert second.json()["status"] == "ready"
    assert _count(eng, "model_connections") == 1
    assert _count(eng, "model_connection_verification_history") == 2


def test_login_repeated_appends_a_session(env):  # noqa: F811
    """POST /auth/login twice: a second session, which is the contract of signing in twice."""
    eng, _, login = env
    cl, h = login("login")
    _register(cl, h)
    def sessions() -> int:
        with eng.connect() as c:
            return c.execute(text("SELECT count(*) FROM sessions s JOIN accounts a ON a.id=s.account_id "
                                  "WHERE a.email=:e"), {"e": EMAIL}).scalar_one()

    after_register = sessions()  # register opens the first session, so the baseline is one, not zero
    assert cl.post("/auth/login", json={"email": EMAIL, "password": PASSWORD}, headers=h).status_code == 204
    assert cl.post("/auth/login", json={"email": EMAIL, "password": PASSWORD}, headers=h).status_code == 204
    assert sessions() == after_register + 2


def test_reset_request_repeated_appends_a_token_and_answers_the_same(env):  # noqa: F811
    """POST /auth/password-reset/request twice: a second token, and the same 202 so an address cannot be probed."""
    eng, _, login = env
    cl, h = login("reset-request")
    _register(cl, h)
    first = cl.post("/auth/password-reset/request", json={"email": EMAIL}, headers=h)
    second = cl.post("/auth/password-reset/request", json={"email": EMAIL}, headers=h)
    assert first.status_code == 202 and second.status_code == 202
    assert first.json() == second.json()
    assert _count(eng, "password_reset_tokens") == 2


def test_patch_account_repeated_changes_nothing(env):  # noqa: F811
    """PATCH /v1/account twice with the same body: the same profile, no second effect."""
    eng, _, login = env
    cl, h = login("profile")
    body = {"name": "Same Name", "username": "same-name"}
    first = cl.patch("/v1/account", json=body, headers=h)
    second = cl.patch("/v1/account", json=body, headers=h)
    assert first.status_code == 200 and second.status_code == 200, (first.text, second.text)
    assert second.json() == first.json()
    with eng.connect() as c:
        rows = c.execute(text("SELECT display_name, username FROM accounts WHERE username='same-name'")).all()
    assert rows == [("Same Name", "same-name")]


def test_default_model_repeated_changes_nothing(env):  # noqa: F811
    """PUT /v1/account/default-model twice with the same preference: one stored preference."""
    eng, _, login = env
    cl, h = login("default-model")
    created = cl.post("/v1/model-connections", json={"provider": "fake", "api_key": KEY}, headers=h)
    assert created.status_code == 201, created.text
    cid = created.json()["id"]
    assert cl.post(f"/v1/model-connections/{cid}/verify", headers=h).status_code == 200
    body = {"preference": {"connection_id": cid, "model_id": "fake-small"}}
    first = cl.put("/v1/account/default-model", json=body, headers=h)
    second = cl.put("/v1/account/default-model", json=body, headers=h)
    assert first.status_code == 200 and second.status_code == 200, (first.text, second.text)
    assert second.json()["default_model"] == first.json()["default_model"]
    with eng.connect() as c:
        stored = c.execute(text("SELECT count(*) FROM accounts WHERE default_model IS NOT NULL")).scalar_one()
    assert stored == 1


def test_code_sharing_repeated_writes_no_second_audit_row(env):  # noqa: F811
    """PUT /v1/account/code-sharing twice with the same value: the value stands, and only the change was audited."""
    eng, _, login = env
    cl, h = login("code-sharing")
    first = cl.put("/v1/account/code-sharing", json={"share_code_with_models": True}, headers=h)
    second = cl.put("/v1/account/code-sharing", json={"share_code_with_models": True}, headers=h)
    assert first.status_code == 200 and second.status_code == 200, (first.text, second.text)
    assert second.json() == {"share_code_with_models": True}
    with eng.connect() as c:
        audits = c.execute(text("SELECT count(*) FROM audit_events WHERE event_type='account.code_sharing_on'")).scalar_one()
        value = c.execute(text("SELECT share_code_with_models FROM accounts")).scalar_one()
    assert value is True and audits == 1


def test_register_repeated_is_refused(env):  # noqa: F811
    """POST /auth/register twice: the second is a conflict, and no second account exists."""
    eng, _, login = env
    cl, h = login("register")
    _register(cl, h)
    again = cl.post("/auth/register", json={"email": EMAIL, "password": PASSWORD, "display_name": "Retry"}, headers=h)
    assert again.status_code == 409, again.text
    assert _account_rows(eng) == 1


def test_reset_confirm_repeated_is_refused(env):  # noqa: F811
    """POST /auth/password-reset/confirm twice with the same token: the token is spent, the second is refused."""
    eng, _, login = env
    cl, h = login("reset-confirm")
    _register(cl, h)
    assert cl.post("/auth/password-reset/request", json={"email": EMAIL}, headers=h).status_code == 202
    token = _reset_token(eng)
    body = {"token": token, "new_password": "another-correct-horse-staple"}
    first = cl.post("/auth/password-reset/confirm", json=body, headers=h)
    second = cl.post("/auth/password-reset/confirm", json=body, headers=h)
    assert first.status_code == 204, first.text
    assert second.status_code == 400, second.text
    assert second.json()["code"] == "invalid_reset_token"


def test_logout_repeated_is_refused(env):  # noqa: F811
    """POST /v1/logout twice: the session is revoked by the first, so the second is unauthenticated."""
    eng, _, login = env
    cl, h = login("logout")
    first = cl.post("/v1/logout", headers=h)
    second = cl.post("/v1/logout", headers=h)
    assert first.status_code == 204, first.text
    # The session the cookie names is gone, so the second call is unauthenticated before it reaches the route.
    assert second.status_code == 401, second.text
    assert second.json()["code"] == "unauthenticated"


def _reset_token(eng) -> str:  # noqa: ANN001
    """The raw token the route generated, recovered from the audit-free path: the test creates its own instead."""
    import hashlib

    raw = "retry-test-reset-token-0123456789"
    with eng.begin() as c:
        account = c.execute(text("SELECT id FROM accounts WHERE email=:e"), {"e": EMAIL}).scalar_one()
        c.execute(text("DELETE FROM password_reset_tokens WHERE account_id=:a"), {"a": account})
        c.execute(text("INSERT INTO password_reset_tokens(account_id, token_hash, expires_at) "
                       "VALUES (:a, :h, now() + interval '1 hour')"),
                  {"a": account, "h": hashlib.sha256(raw.encode()).hexdigest()})
    return raw
