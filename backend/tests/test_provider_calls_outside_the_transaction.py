"""ERR-24: a route asks a provider with no database transaction open.

A transaction held across a network round trip sits idle until the provider answers, and PostgreSQL terminates a
session that has been idle inside a transaction for longer than ``idle_in_transaction_timeout_ms``. The statement after
the call then runs on a session that is gone: the caller waits for the provider, and the request fails after the wait.
These tests hold the provider and GitHub past a one-second bound, require the route to answer what it answered before,
and read ``pg_stat_activity`` while the call is in flight so the guard does not depend on how long the machine takes.
"""

from __future__ import annotations

import time

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.engine import Engine
from tests.helpers import KeyedClient
from tests.test_api_flow import ORIGIN, SECRET, setup_project, zip_bytes
from tests.test_foundation_units import NOW

from tracex.agents.models.gateway import ModelGateway
from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.model_contracts import ModelProfile
from tracex.core.settings import Settings
from tracex.infrastructure.database.session import make_engine
from tracex.infrastructure.storage.objects import LocalObjectStore
from tracex.modules.github_intake.client import Repository, StubGitHubClient
from tracex.modules.identity import sessions
from tracex.security.session_policy import COOKIE_NAME, csrf_for, hash_token

BOUND_MS = 1000
SLOW_SECONDS = 1.6
REPOS = [Repository(1, "acme/web", True, "main")]
INSTALL_URL = "https://github.com/apps/tracex-dev/installations/new"


def idle_in_transaction(eng: Engine) -> int:
    """Sessions of this test database sitting idle inside an open transaction, other than the one asking."""
    with eng.connect() as c:
        return c.execute(
            text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                 "AND state = 'idle in transaction' AND pid <> pg_backend_pid()")
        ).scalar_one()


@pytest.fixture()
def world(migrated_url, tmp_path):  # noqa: ANN001
    """An app whose connections carry a one-second idle-in-transaction bound, and a stub GitHub."""
    eng = make_engine(migrated_url, idle_in_transaction_timeout_ms=BOUND_MS)
    stub = StubGitHubClient({"111": REPOS}, account=("acme", "User"))
    settings = Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                        secret_store_dir=tmp_path / "sec", github_app_id="1", github_app_slug="tracex-dev")
    app = create_app(eng, settings, load_limits(), clock=lambda: NOW, store=LocalObjectStore(tmp_path / "obj"),
                     github=stub)

    def login(subject: str) -> tuple[KeyedClient, dict[str, str], str]:
        with eng.begin() as c:
            account = c.execute(text("INSERT INTO accounts(email) VALUES (:s || '@t.test') RETURNING id"),
                                {"s": subject}).scalar_one()
            token = sessions.create_session(c, account, NOW, 3600)
        client = KeyedClient(app, base_url=ORIGIN, raise_server_exceptions=False)
        client.cookies.set(COOKIE_NAME, token)
        return client, {"Origin": ORIGIN, "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(token))}, str(account)

    yield eng, login, stub, app
    eng.dispose()


def ready_connection(eng: Engine, project_id: str) -> object:
    with eng.begin() as c:
        account = c.execute(text("SELECT account_id FROM projects WHERE id=:p"), {"p": project_id}).scalar_one()
        return c.execute(
            text("INSERT INTO model_connections(account_id,provider,secret_ref,status,verified_at) "
                 "VALUES (:a,'openai','secret://k','ready',now()) RETURNING id"),
            {"a": account},
        ).scalar_one()


def test_a_scan_is_created_when_the_provider_takes_longer_than_the_idle_bound(world, monkeypatch):  # noqa: ANN001
    eng, login, _stub, _app = world
    client, headers, _account = login("scan")
    project_id, asset_id, _, _ = setup_project(client, headers, zip_bytes({"a.js": b"1"}))
    connection_id = ready_connection(eng, project_id)
    seen: dict[str, int] = {}

    async def slow_catalogue(_gateway, _connection):
        seen["idle"] = idle_in_transaction(eng)
        time.sleep(SLOW_SECONDS)
        return {"gpt-example": ModelProfile(max_output_tokens=1024, timeout_seconds=21)}

    monkeypatch.setattr(ModelGateway, "catalogue", slow_catalogue)
    created = client.post(f"/v1/projects/{project_id}/scans",
                          json={"asset_id": asset_id, "model_connection_id": str(connection_id),
                                "model_id": "gpt-example"},
                          headers={**headers, "Idempotency-Key": "err24-scan-1"})
    assert seen["idle"] == 0, "a transaction was open while the provider was asked for its catalogue"
    assert created.status_code == 202, created.text
    with eng.begin() as c:
        runs = c.execute(text("SELECT count(*) FROM review_runs WHERE project_id=:p"), {"p": project_id}).scalar_one()
    assert runs == 1


def test_the_install_callback_registers_when_github_takes_longer_than_the_idle_bound(world, monkeypatch):  # noqa: ANN001
    eng, login, stub, _app = world
    client, _headers, account = login("gh")
    with eng.begin() as c:
        project_id = str(c.execute(text("INSERT INTO projects(account_id, name) VALUES (:a, 'web') RETURNING id"),
                                   {"a": account}).scalar_one())
    started = client.get(f"/v1/github/install/start?project_id={project_id}", follow_redirects=False)
    assert started.status_code == 302, started.text
    state = started.headers["location"].split("state=")[1].split("&")[0]
    seen: dict[str, int] = {}
    real = stub.get_installation

    def slow_get_installation(installation_id: str):
        seen["idle"] = idle_in_transaction(eng)
        time.sleep(SLOW_SECONDS)
        return real(installation_id)

    monkeypatch.setattr(stub, "get_installation", slow_get_installation)
    done = client.get(f"/v1/github/install/callback?state={state}&setup_action=install&installation_id=111",
                      follow_redirects=False)
    assert seen["idle"] == 0, "a transaction was open while GitHub was asked for the installation"
    assert done.status_code == 302, done.text
    assert "github_connection=" in done.headers["location"], done.headers["location"]
    with eng.begin() as c:
        row = c.execute(text("SELECT install_id, state FROM github_connections")).one()
    assert (row.install_id, row.state) == ("111", "active")


def test_the_guard_sees_an_idle_transaction_when_one_is_held(world):  # noqa: ANN001
    """The check itself: a transaction held across a sleep is visible, so the two tests above are not vacuous."""
    eng, _login, _stub, _app = world
    held = eng.connect()
    try:
        tx = held.begin()
        held.execute(text("SELECT 1"))
        time.sleep(SLOW_SECONDS / 4)
        assert idle_in_transaction(eng) == 1
        tx.rollback()
    finally:
        held.close()
    assert idle_in_transaction(eng) == 0
