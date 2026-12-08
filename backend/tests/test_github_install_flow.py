"""The one-click install: the browser leaves for GitHub and comes back with an installation.

GitHub is mocked at the client boundary, the way the rest of the intake tests do it: the routes, the state, the
read-only rule and the redirects are the real ones.
"""

from __future__ import annotations

from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from tests.helpers import KeyedClient
from tests.test_api_flow import ORIGIN, SECRET, env  # noqa: F401
from tests.test_foundation_units import NOW

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.modules.github_intake import oauth
from tracex.modules.github_intake.client import Repository, StubGitHubClient
from tracex.modules.identity import sessions
from tracex.security.session_policy import COOKIE_NAME, csrf_for, hash_token

REPOS = [Repository(1, "acme/web", True, "main")]
INSTALL_URL = "https://github.com/apps/tracex-dev/installations/new"


@pytest.fixture
def world(env, fresh_db_url, tmp_path):  # noqa: F811
    """An app with a stub GitHub client, a movable clock, and a way to sign in as a fresh account."""
    eng, store, _ = env
    stub = StubGitHubClient({"111": REPOS}, account=("ibrahim-al-jid", "User"))
    clock = [NOW]
    settings = Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                        secret_store_dir=tmp_path / "sec3", github_app_id="1", github_app_slug="tracex-dev")
    app = create_app(eng, settings, load_limits(), clock=lambda: clock[0], store=store, github=stub)

    def as_account(subject: str) -> tuple[KeyedClient, dict[str, str], str]:
        with eng.begin() as c:
            acc = c.execute(text("INSERT INTO accounts(email) VALUES (:s || '@g.test') RETURNING id"),
                            {"s": subject}).scalar_one()
            token = sessions.create_session(c, acc, clock[0], 3600)
        client = KeyedClient(app, base_url=ORIGIN)
        client.cookies.set(COOKIE_NAME, token)
        return client, {"Origin": ORIGIN, "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(token))}, str(acc)

    def a_project(account_id: str, name: str = "web") -> str:
        with eng.begin() as c:
            return str(c.execute(text("INSERT INTO projects(account_id, name) VALUES (:a, :n) RETURNING id"),
                                 {"a": account_id, "n": name}).scalar_one())

    return eng, stub, clock, as_account, a_project, app


def get(client, path):
    """A redirect is the answer here, not a step to follow: the browser's next move is what the test asserts."""
    return client.get(path, follow_redirects=False)


def _state_from(response) -> str:
    return parse_qs(urlparse(response.headers["location"]).query)["state"][0]


def test_start_sends_the_browser_to_github_with_a_state_this_session_keeps(world) -> None:
    eng, _stub, _clock, as_account, _a_project, _app = world
    client, _h, _acc = as_account("a")
    r = get(client, "/v1/github/install/start")
    assert r.status_code == 302, r.text
    assert r.headers["location"].startswith(INSTALL_URL + "?state=")
    state = _state_from(r)
    with eng.begin() as c:
        stored = c.execute(text("SELECT github_install_state_hash FROM sessions ORDER BY created_at DESC LIMIT 1")
                           ).scalar_one()
    # Only the hash is kept: the state itself is in the browser's address bar and nowhere else.
    assert stored == hash_token(state) and stored != state


def test_each_start_issues_a_new_state(world) -> None:
    _eng, _stub, _clock, as_account, _a_project, _app = world
    client, _h, _acc = as_account("a")
    assert _state_from(get(client, "/v1/github/install/start")) != _state_from(get(client, "/v1/github/install/start"))


def test_the_callback_registers_the_installation_and_returns_to_the_intake_screen(world) -> None:
    eng, _stub, _clock, as_account, a_project, _app = world
    client, _h, account_id = as_account("a")
    project_id = a_project(account_id)
    state = _state_from(get(client, f"/v1/github/install/start?project_id={project_id}"))
    r = get(client, f"/v1/github/install/callback?state={state}&setup_action=install&installation_id=111")
    assert r.status_code == 302, r.text
    location = urlparse(r.headers["location"])
    assert location.path == f"/projects/{project_id}/intake"
    connection_id = parse_qs(location.query)["github_connection"][0]
    with eng.begin() as c:
        row = c.execute(text("SELECT install_id, state FROM github_connections WHERE id=:i"),
                        {"i": connection_id}).one()
    assert (row.install_id, row.state) == ("111", "active")
    # The state is spent: the session holds nothing for the next callback to match.
    with eng.begin() as c:
        assert c.execute(text("SELECT github_install_state_hash FROM sessions")).scalar_one() is None
    assert get(client, "/v1/github/installations").json()["items"][0]["id"] == connection_id


def test_a_replayed_callback_registers_nothing_twice(world) -> None:
    eng, _stub, _clock, as_account, a_project, _app = world
    client, _h, account_id = as_account("a")
    project_id = a_project(account_id)
    state = _state_from(get(client, f"/v1/github/install/start?project_id={project_id}"))
    url = f"/v1/github/install/callback?state={state}&setup_action=install&installation_id=111"
    assert get(client, url).status_code == 302
    replay = get(client, url)
    assert replay.status_code == 302
    assert parse_qs(urlparse(replay.headers["location"]).query)["github_error"] == ["github_install_state_invalid"]
    with eng.begin() as c:
        assert c.execute(text("SELECT count(*) FROM github_connections")).scalar_one() == 1


def test_a_state_issued_to_one_session_is_refused_for_another(world) -> None:
    _eng, _stub, _clock, as_account, a_project, _app = world
    mine, _h, account_id = as_account("a")
    other, _h2, _other_id = as_account("b")
    project_id = a_project(account_id)
    state = _state_from(get(mine, f"/v1/github/install/start?project_id={project_id}"))
    r = get(other, f"/v1/github/install/callback?state={state}&setup_action=install&installation_id=111")
    assert r.status_code == 302
    assert parse_qs(urlparse(r.headers["location"]).query)["github_error"] == ["github_install_state_invalid"]


def test_an_expired_state_is_refused(world) -> None:
    _eng, _stub, clock, as_account, a_project, _app = world
    client, _h, account_id = as_account("a")
    project_id = a_project(account_id)
    state = _state_from(get(client, f"/v1/github/install/start?project_id={project_id}"))
    clock[0] = NOW + timedelta(minutes=11)
    r = get(client, f"/v1/github/install/callback?state={state}&setup_action=install&installation_id=111")
    assert r.status_code == 302
    assert parse_qs(urlparse(r.headers["location"]).query)["github_error"] == ["github_install_state_invalid"]


def test_an_installation_that_grants_more_than_read_is_sent_back_with_the_reason(world) -> None:
    eng, stub, _clock, as_account, a_project, _app = world
    stub.permissions = {"contents": "write"}
    client, _h, account_id = as_account("a")
    project_id = a_project(account_id)
    state = _state_from(get(client, f"/v1/github/install/start?project_id={project_id}"))
    r = get(client, f"/v1/github/install/callback?state={state}&setup_action=install&installation_id=111")
    assert r.status_code == 302
    assert parse_qs(urlparse(r.headers["location"]).query)["github_error"] == ["github_permissions_not_read_only"]
    with eng.begin() as c:
        assert c.execute(text("SELECT count(*) FROM github_connections")).scalar_one() == 0


def test_an_organisation_that_approves_by_request_waits(world) -> None:
    eng, _stub, _clock, as_account, a_project, _app = world
    client, _h, account_id = as_account("a")
    project_id = a_project(account_id)
    state = _state_from(get(client, f"/v1/github/install/start?project_id={project_id}"))
    r = get(client, f"/v1/github/install/callback?state={state}&setup_action=request")
    assert r.status_code == 302
    assert parse_qs(urlparse(r.headers["location"]).query)["github_error"] == ["github_install_requested"]
    with eng.begin() as c:
        assert c.execute(text("SELECT count(*) FROM github_connections")).scalar_one() == 0


def test_a_callback_without_an_installation_is_refused(world) -> None:
    _eng, _stub, _clock, as_account, a_project, _app = world
    client, _h, account_id = as_account("a")
    project_id = a_project(account_id)
    state = _state_from(get(client, f"/v1/github/install/start?project_id={project_id}"))
    r = get(client, f"/v1/github/install/callback?state={state}&setup_action=install")
    assert r.status_code == 302
    assert parse_qs(urlparse(r.headers["location"]).query)["github_error"] == ["github_install_incomplete"]


def test_start_checks_the_project_belongs_to_the_caller(world) -> None:
    _eng, _stub, _clock, as_account, a_project, _app = world
    _mine, _h, _id = as_account("a")
    other, _h2, other_id = as_account("b")
    their_project = a_project(other_id)
    assert get(other, f"/v1/github/install/start?project_id={their_project}").status_code == 302
    mine_client, _h3, _mine_id = as_account("c")
    assert get(mine_client, f"/v1/github/install/start?project_id={their_project}").status_code == 404


def test_the_install_routes_need_a_session(world) -> None:
    _eng, _stub, _clock, _as_account, _a_project, app = world
    anonymous = KeyedClient(app, base_url=ORIGIN)
    for path in ("/v1/github/install/start", "/v1/github/install/callback?state=x"):
        r = get(anonymous, path)
        assert r.status_code == 401, path
        assert r.json()["code"] == "unauthenticated"


def test_without_an_app_configured_start_answers_unavailable(env, fresh_db_url, tmp_path) -> None:  # noqa: F811
    eng, store, _ = env
    app = create_app(eng, Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                                   secret_store_dir=tmp_path / "sec4"), load_limits(), clock=lambda: NOW, store=store,
                     github=StubGitHubClient({"111": REPOS}))
    with eng.begin() as c:
        acc = c.execute(text("INSERT INTO accounts(email) VALUES ('off@g.test') RETURNING id")).scalar_one()
        token = sessions.create_session(c, acc, NOW, 3600)
    client = KeyedClient(app, base_url=ORIGIN)
    client.cookies.set(COOKIE_NAME, token)
    r = get(client, "/v1/github/install/start")
    assert r.status_code == 503
    assert r.json()["code"] == "unavailable"


def test_oauth_connects_the_authenticated_account_and_ignores_browser_installation_ids(world, tmp_path, monkeypatch):
    eng, stub, clock, as_account, a_project, _app = world
    original, headers, account_id = as_account("oauth")
    project = a_project(account_id)
    settings = Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN], secret_store_dir=tmp_path / "oauth",
                        object_store_dir=tmp_path / "objects", github_app_id="1", github_app_slug="tracex-dev",
                        github_app_client_id="test-client", github_app_client_secret=SecretStr("mock-secret"))
    client = KeyedClient(create_app(eng, settings, load_limits(), clock=lambda: clock[0], github=stub), base_url=ORIGIN)
    client.cookies.set(COOKIE_NAME, original.cookies.get(COOKIE_NAME))

    attempts = iter([None, "111"])
    monkeypatch.setattr(oauth, "personal_installation", lambda *_: next(attempts))
    start = get(client, f"/v1/github/install/start?project_id={project}")
    assert start.headers["location"].startswith(oauth.AUTHORIZE + "?")
    assert parse_qs(urlparse(start.headers["location"]).query)["code_challenge_method"] == ["S256"]
    callback = "/v1/github/install/callback"
    install = get(client, f"{callback}?state={_state_from(start)}&code=first")
    assert install.headers["location"].startswith(INSTALL_URL + "?")
    authorize = get(client, f"{callback}?state={_state_from(install)}&installation_id=999")
    assert authorize.headers["location"].startswith(oauth.AUTHORIZE + "?")
    linked = get(client, f"{callback}?state={_state_from(authorize)}&code=second&installation_id=999")
    assert linked.headers["location"].startswith(f"{ORIGIN}/projects/{project}/intake?github_connection=")
    assert get(client, "/v1/github/installations").json()["items"][0]["installation_id"] == "111"
    assert client.post("/v1/github/installations", headers=headers, json={"installation_id": "111"}).status_code == 503
