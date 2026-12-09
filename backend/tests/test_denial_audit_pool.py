"""A refusal is recorded once the request's connection is back in the pool, so a denial never needs a second one.

The denial used to be written on a second pooled connection while the request still held its own. With a pool of one
the request waited for a connection only it could release, the wait timed out, and the refusal was answered as a
service error instead of a 404. This drives that pool: the refusal keeps its status, the denial is still recorded, and
the pool is free afterwards.
"""

from __future__ import annotations

from pathlib import Path

from alembic import command
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from tests.conftest import alembic_config
from tests.helpers import KeyedClient
from tests.test_foundation_units import NOW

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.infrastructure.storage.objects import LocalObjectStore
from tracex.modules.identity import sessions
from tracex.security.session_policy import COOKIE_NAME, csrf_for, hash_token

ORIGIN = "https://localhost"
SECRET = "x" * 40


def _pool_of_one(url: str, tmp_path: Path) -> tuple[Engine, KeyedClient, dict[str, str], str]:
    """An app whose pool holds one connection, a caller signed in on it, and another account's project."""
    setup = create_engine(url)
    with setup.begin() as conn:
        mine = conn.execute(text("INSERT INTO accounts(email) VALUES ('a@x.test') RETURNING id")).scalar_one()
        other = conn.execute(text("INSERT INTO accounts(email) VALUES ('b@x.test') RETURNING id")).scalar_one()
        foreign = conn.execute(text("INSERT INTO projects(account_id,name) VALUES (:a,'theirs') RETURNING id"),
                               {"a": other}).scalar_one()
        token = sessions.create_session(conn, mine, NOW, 3600)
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
    return tiny, client, headers, str(foreign)


def test_a_refusal_keeps_its_status_and_is_recorded_on_a_pool_of_one(fresh_db_url: str, tmp_path: Path) -> None:
    command.upgrade(alembic_config(fresh_db_url), "head")
    tiny, client, headers, foreign = _pool_of_one(fresh_db_url, tmp_path)

    refused = client.get(f"/v1/projects/{foreign}", headers=headers)
    assert refused.status_code == 404, refused.text  # the refusal, not the pool
    assert refused.json()["code"] == "not_found"
    assert refused.json()["request_id"]

    with tiny.connect() as c:
        rows = c.execute(text("SELECT event_type, outcome, target_id FROM audit_events "
                              "WHERE event_type='project.access' ORDER BY occurred_at")).all()
    assert [(r.event_type, r.outcome) for r in rows] == [("project.access", "denied")]
    assert rows[0].target_id == foreign

    # The connection came back: an ordinary request is answered rather than waiting for the pool.
    assert client.get("/v1/projects", headers=headers).status_code == 200
