"""UNC-01: a sync `Connection` is created and used on one thread.

SQLAlchemy does not support sharing a `Connection` across threads. These routes used to take one from a FastAPI
dependency, which runs on the event loop thread, and then hand it to `asyncio.to_thread`, which runs it on a worker
thread. That works only because the dependency never touches the connection again: the code is correct by ordering,
not by contract. This listens to the engine and records any statement, commit or rollback run on a thread other than
the one that created the connection, so the ordering assumption is now a test. Only the violations raised by the
request under test are asserted: the flow that sets a project up runs other routes, and this test is not the place to
judge them.
"""

from __future__ import annotations

import threading

import pytest
from pydantic import SecretStr
from sqlalchemy import event, text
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
from tracex.modules.identity import sessions
from tracex.security.session_policy import COOKIE_NAME, csrf_for, hash_token


def watch_threads(eng: Engine) -> list[str]:
    """Every use of a connection on a thread other than the one that created it, as a readable line each."""
    owner: dict[int, int] = {}
    kept: list[object] = []  # holds the Connection objects so an id is never reused while the test runs
    violations: list[str] = []

    def check(conn: object, what: str) -> None:  # noqa: ANN401
        made = owner.get(id(conn))
        if made is not None and made != threading.get_ident():
            violations.append(f"{what} ran on thread {threading.get_ident()} for a connection made on thread {made}")

    @event.listens_for(eng, "engine_connect")
    def created(conn):  # noqa: ANN001
        owner[id(conn)] = threading.get_ident()
        kept.append(conn)

    @event.listens_for(eng, "before_cursor_execute")
    def before(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        check(conn, " ".join(statement.split())[:90])

    @event.listens_for(eng, "commit")
    def committed(conn):  # noqa: ANN001
        check(conn, "COMMIT")

    @event.listens_for(eng, "rollback")
    def rolled_back(conn):  # noqa: ANN001
        check(conn, "ROLLBACK")

    return violations


@pytest.fixture()
def world(migrated_url, tmp_path):  # noqa: ANN001
    eng = make_engine(migrated_url)
    settings = Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN], secret_store_dir=tmp_path / "sec")
    app = create_app(eng, settings, load_limits(), clock=lambda: NOW, store=LocalObjectStore(tmp_path / "obj"))
    violations = watch_threads(eng)

    def login(subject: str) -> tuple[KeyedClient, dict[str, str]]:
        with eng.begin() as c:
            account = c.execute(text("INSERT INTO accounts(email) VALUES (:s || '@t.test') RETURNING id"),
                                {"s": subject}).scalar_one()
            token = sessions.create_session(c, account, NOW, 3600)
        client = KeyedClient(app, base_url=ORIGIN, raise_server_exceptions=False)
        client.cookies.set(COOKIE_NAME, token)
        return client, {"Origin": ORIGIN, "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(token))}

    yield eng, login, violations
    eng.dispose()


def ready_connection(eng: Engine, project_id: str) -> object:
    with eng.begin() as c:
        account = c.execute(text("SELECT account_id FROM projects WHERE id=:p"), {"p": project_id}).scalar_one()
        return c.execute(
            text("INSERT INTO model_connections(account_id,provider,secret_ref,status,verified_at) "
                 "VALUES (:a,'openai','secret://k','ready',now()) RETURNING id"),
            {"a": account},
        ).scalar_one()


def pin_catalogue(monkeypatch) -> None:  # noqa: ANN001
    async def catalogue(_gateway, _connection):
        return {"gpt-example": ModelProfile(max_output_tokens=1024, timeout_seconds=21)}

    monkeypatch.setattr(ModelGateway, "catalogue", catalogue)


def test_a_scan_creation_uses_each_connection_on_the_thread_that_made_it(world, monkeypatch):  # noqa: ANN001
    eng, login, violations = world
    client, headers = login("scan")
    project_id, asset_id, _, _ = setup_project(client, headers, zip_bytes({"a.js": b"1"}))
    connection_id = ready_connection(eng, project_id)
    pin_catalogue(monkeypatch)
    before = len(violations)
    created = client.post(f"/v1/projects/{project_id}/scans",
                          json={"asset_id": asset_id, "model_connection_id": str(connection_id),
                                "model_id": "gpt-example"},
                          headers={**headers, "Idempotency-Key": "unc01-scan-1"})
    assert created.status_code == 202, created.text
    assert violations[before:] == []


def test_setting_the_default_model_uses_each_connection_on_the_thread_that_made_it(world, monkeypatch):  # noqa: ANN001
    eng, login, violations = world
    client, headers = login("account")
    project_id, _, _, _ = setup_project(client, headers, zip_bytes({"a.js": b"2"}))
    connection_id = ready_connection(eng, project_id)
    pin_catalogue(monkeypatch)
    before = len(violations)
    chosen = client.put("/v1/account/default-model",
                        json={"preference": {"connection_id": str(connection_id), "model_id": "gpt-example"}},
                        headers=headers)
    assert chosen.status_code == 200, chosen.text
    assert chosen.json()["default_model"]["model_id"] == "gpt-example"
    assert violations[before:] == []
