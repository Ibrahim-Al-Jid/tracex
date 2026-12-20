"""IMP-46: the routes that call a provider or GitHub spend the account's provider bucket.

The catalogue read and the installation discovery are round trips made on the account's behalf, and they are neither
mutations nor scans, so they touched no limit: one account could drive a provider's rate limit or its bill without
meeting a bucket. These tests record every rate-limit call the app makes and require the provider bucket to be spent by
each of the three paths, and not to be spent when no provider is asked at all.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from tests.helpers import KeyedClient
from tests.test_api_flow import ORIGIN, SECRET, env, setup_project, zip_bytes  # noqa: F401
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
from tracex.security import rate_limit
from tracex.security.session_policy import COOKIE_NAME, csrf_for, hash_token

REPOS = [Repository(1, "acme/web", True, "main")]


def record(monkeypatch):  # noqa: ANN001, ANN201
    """Every (action, key) the app spends, delegated to the real limiter so the behaviour is unchanged."""
    spent: list[tuple[str, str]] = []
    original = rate_limit.PostgresRateLimiter.check

    def check(self, action, key):  # noqa: ANN001
        spent.append((action, key))
        return original(self, action, key)

    monkeypatch.setattr(rate_limit.PostgresRateLimiter, "check", check)
    return spent


@pytest.fixture()
def world(migrated_url, tmp_path):  # noqa: ANN001, ANN201
    eng = make_engine(migrated_url)
    stub = StubGitHubClient({"111": REPOS}, account=("acme", "User"))
    settings = Settings(session_secret=SECRET, allowed_origins=[ORIGIN], secret_store_dir=tmp_path / "sec",
                        github_app_id="1", github_app_slug="tracex-dev")
    app = create_app(eng, settings, load_limits(), clock=lambda: NOW, store=LocalObjectStore(tmp_path / "obj"),
                     github=stub)

    def login(subject):  # noqa: ANN001, ANN202
        with eng.begin() as c:
            account = c.execute(text("INSERT INTO accounts(email) VALUES (:s || '@t.test') RETURNING id"),
                                {"s": subject}).scalar_one()
            token = sessions.create_session(c, account, NOW, 3600)
        client = KeyedClient(app, base_url=ORIGIN, raise_server_exceptions=False)
        client.cookies.set(COOKIE_NAME, token)
        return client, {"Origin": ORIGIN, "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(token))}, str(account)

    yield eng, login
    eng.dispose()


def catalogue(monkeypatch):  # noqa: ANN001
    async def answer(_gateway, _connection):
        return {"gpt-example": ModelProfile(max_output_tokens=1024, timeout_seconds=21)}

    monkeypatch.setattr(ModelGateway, "catalogue", answer)


def ready(eng, project_id):  # noqa: ANN001, ANN202
    with eng.begin() as c:
        account = c.execute(text("SELECT account_id FROM projects WHERE id=:p"), {"p": project_id}).scalar_one()
        return c.execute(
            text("INSERT INTO model_connections(account_id,provider,secret_ref,status,verified_at) "
                 "VALUES (:a,'openai','secret://k','ready',now()) RETURNING id"), {"a": account}).scalar_one()


def test_creating_a_scan_that_asks_a_provider_spends_the_bucket(world, monkeypatch):  # noqa: ANN001
    eng, login = world
    client, headers, account = login("scan")
    project_id, asset_id, _, _ = setup_project(client, headers, zip_bytes({"a.js": b"1"}))
    connection_id = ready(eng, project_id)
    catalogue(monkeypatch)
    spent = record(monkeypatch)
    created = client.post(f"/v1/projects/{project_id}/scans",
                          json={"asset_id": asset_id, "model_connection_id": str(connection_id),
                                "model_id": "gpt-example"}, headers={**headers, "Idempotency-Key": "imp46-scan-1"})
    assert created.status_code == 202, created.text
    assert ("provider_call", account) in spent


def test_a_scan_that_asks_no_provider_spends_nothing(world, monkeypatch):  # noqa: ANN001
    eng, login = world
    client, headers, account = login("plain")
    project_id, asset_id, _, _ = setup_project(client, headers, zip_bytes({"a.js": b"2"}))
    spent = record(monkeypatch)
    created = client.post(f"/v1/projects/{project_id}/scans", json={"asset_id": asset_id}, headers=headers)
    assert created.status_code == 202, created.text
    assert ("provider_call", account) not in spent


def test_setting_a_default_model_spends_the_bucket(world, monkeypatch):  # noqa: ANN001
    eng, login = world
    client, headers, account = login("default")
    project_id, _, _, _ = setup_project(client, headers, zip_bytes({"a.js": b"3"}))
    connection_id = ready(eng, project_id)
    catalogue(monkeypatch)
    spent = record(monkeypatch)
    chosen = client.put("/v1/account/default-model",
                        json={"preference": {"connection_id": str(connection_id), "model_id": "gpt-example"}},
                        headers=headers)
    assert chosen.status_code == 200, chosen.text
    assert ("provider_call", account) in spent


def test_installation_discovery_spends_the_bucket(world, monkeypatch):  # noqa: ANN001
    _eng, login = world
    client, headers, account = login("discovery")
    spent = record(monkeypatch)
    listed = client.get("/v1/github/available-installations", headers=headers)
    assert listed.status_code == 200, listed.text
    assert ("provider_call", account) in spent
