"""A pool timeout is a service condition, so it answers a retryable 503 and not a 500.

`docs/foundation/scale-budget.md` option A: the pool is bounded (5 held, 10 more allowed, 5 seconds to wait), and a
request that cannot get a connection is told to retry instead of being told something went wrong. Before this, the
wait ended in the generic handler: a 500 `internal_error` after thirty seconds, which a client has no reason to retry.
"""

from __future__ import annotations

from pathlib import Path

from alembic import command
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from tests.conftest import alembic_config
from tests.test_api_flow import NOW, ORIGIN, SECRET, KeyedClient, csrf_for, hash_token

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.infrastructure.storage.objects import LocalObjectStore
from tracex.modules.identity import sessions
from tracex.security.session_policy import COOKIE_NAME


def _app_with_one_connection(url: str, tmp_path: Path) -> tuple[Engine, object, str, dict[str, str]]:
    """An app whose pool holds a single connection, and a session cookie that is valid for it."""
    setup = create_engine(url)
    with setup.begin() as conn:
        account = conn.execute(text("INSERT INTO accounts(email) VALUES ('a@x.test') RETURNING id")).scalar_one()
        token = sessions.create_session(conn, account, NOW, 3600)
    setup.dispose()
    tiny = create_engine(url, pool_size=1, max_overflow=0, pool_timeout=0.2, pool_pre_ping=True)
    app = create_app(
        tiny,
        Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN], secret_store_dir=tmp_path / "sec"),
        load_limits(),
        clock=lambda: NOW,
        store=LocalObjectStore(tmp_path / "obj"),
    )
    client = KeyedClient(app, base_url=ORIGIN)
    client.cookies.set(COOKIE_NAME, token)
    headers = {"Origin": ORIGIN, "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(token))}
    return tiny, client, token, headers


def test_a_pool_timeout_answers_503_and_not_500(fresh_db_url, tmp_path) -> None:
    command.upgrade(alembic_config(fresh_db_url), "head")
    tiny, client, _, headers = _app_with_one_connection(fresh_db_url, tmp_path)
    with tiny.connect() as held:  # the only connection the pool has
        held.execute(text("SELECT 1"))
        refused = client.get("/v1/projects", headers=headers)
    assert refused.status_code == 503, refused.text
    body = refused.json()
    assert body["code"] == "unavailable"
    assert body["retryable"] is True
    assert body["message"] == "The service is busy; retry shortly."
    assert body["request_id"]  # the envelope is the ordinary one, not a bare error
    # The same request succeeds once the connection is free: the 503 was the pool, nothing else.
    assert client.get("/v1/projects", headers=headers).status_code == 200
