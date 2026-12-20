"""Both shapes of an upload intent's stored reference are read (IMP-52).

``upload_intents.object_version`` exists as a column before anything writes it, and nothing backfills the rows that
already carry the version packed into ``object_key`` as ``key@version``. So two shapes are live at once and every
reader has to accept both: the ingestion path that stores and finalizes, and the maintenance sweep that reclaims bytes.
The new shape wins where the column is set, because that is what the writer produces now.
"""

from __future__ import annotations

import hashlib
import io
import zipfile
from datetime import UTC, datetime, timedelta

import pytest
from alembic import command
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from tests.conftest import alembic_config
from tests.helpers import KeyedClient

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.infrastructure.storage.objects import LocalObjectStore
from tracex.modules.identity import sessions
from tracex.modules.ingestion.service import stored_ref
from tracex.modules.maintenance.service import run_pass
from tracex.security.session_policy import COOKIE_NAME, csrf_for, hash_token

ORIGIN = "https://localhost"
SECRET = "s" * 40
NOW = datetime(2026, 1, 1, tzinfo=UTC)


def zip_bytes(files: dict[str, bytes]) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for name, body in files.items():
            z.writestr(zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0)), body)
    return b.getvalue()


@pytest.fixture()
def env(fresh_db_url, tmp_path):
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    store = LocalObjectStore(tmp_path / "obj")
    app = create_app(eng, Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                                   secret_store_dir=tmp_path / "sec", object_store_dir=tmp_path / "obj"),
                     load_limits(), clock=lambda: NOW, store=store)
    with eng.begin() as c:
        account = c.execute(text("INSERT INTO accounts(email) VALUES ('shapes@x.test') RETURNING id")).scalar_one()
        token = sessions.create_session(c, account, NOW, 3600)
    client = KeyedClient(app, base_url=ORIGIN)
    client.cookies.set(COOKIE_NAME, token)
    headers = {"Origin": ORIGIN, "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(token))}
    yield eng, store, client, headers
    eng.dispose()


def start(env, name: str = "shapes") -> tuple[str, str, str, bytes]:
    _eng, _store, client, headers = env
    pid = client.post("/v1/projects", json={"name": name}, headers=headers).json()["id"]
    aid = client.post(f"/v1/projects/{pid}/assets", json={"identifier": "repo"}, headers=headers).json()["id"]
    data = zip_bytes({"a.js": b"x=1"})
    intent = client.post(f"/v1/projects/{pid}/upload-intents", headers=headers,
                         json={"asset_id": aid, "expected_size": len(data),
                               "expected_digest": hashlib.sha256(data).hexdigest()}).json()
    return pid, aid, intent["id"], data


def pack_old_shape(eng, intent_id: str) -> None:
    """Turn a row back into the shape one written before the column has: version packed into the key."""
    with eng.begin() as c:
        row = c.execute(text("SELECT object_key, object_version FROM upload_intents WHERE id=:i"),
                        {"i": intent_id}).one()
        c.execute(text("UPDATE upload_intents SET object_key=:k, object_version=NULL WHERE id=:i"),
                  {"k": f"{row.object_key}@{row.object_version}", "i": intent_id})


def test_the_helper_reads_both_shapes() -> None:
    assert stored_ref("projects/p/uploads/i.zip@abc", None) == stored_ref("projects/p/uploads/i.zip", "abc")
    assert stored_ref("projects/p/uploads/i.zip", None).version is None
    assert stored_ref("projects/p/uploads/i.zip", "v").key == "projects/p/uploads/i.zip"


def test_a_new_upload_writes_the_column_and_not_a_packed_key(env) -> None:
    eng, store, client, headers = env
    pid, _aid, intent_id, data = start(env)
    assert client.put(f"/v1/projects/{pid}/upload-intents/{intent_id}/content", headers=headers,
                      content=data).status_code == 204

    with eng.connect() as c:
        row = c.execute(text("SELECT object_key, object_version FROM upload_intents WHERE id=:i"),
                        {"i": intent_id}).one()
    assert "@" not in row.object_key
    assert row.object_version and row.object_version.count("-") == 1

    assert client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers,
                       json={"intent_id": intent_id}).status_code == 201


def test_a_row_in_the_old_shape_still_finalizes(env) -> None:
    eng, store, client, headers = env
    pid, _aid, intent_id, data = start(env, "old-shape")
    assert client.put(f"/v1/projects/{pid}/upload-intents/{intent_id}/content", headers=headers,
                      content=data).status_code == 204
    pack_old_shape(eng, intent_id)

    assert client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers,
                       json={"intent_id": intent_id}).status_code == 201


def test_the_sweep_reclaims_bytes_from_either_shape(env) -> None:
    eng, store, client, headers = env
    limits = load_limits()
    old_pid, _a1, old_id, old_data = start(env, "old")
    new_pid, _a2, new_id, new_data = start(env, "new")
    for pid, intent_id, data in ((old_pid, old_id, old_data), (new_pid, new_id, new_data)):
        assert client.put(f"/v1/projects/{pid}/upload-intents/{intent_id}/content", headers=headers,
                          content=data).status_code == 204
    pack_old_shape(eng, old_id)
    with eng.begin() as c:
        c.execute(text("UPDATE upload_intents SET expires_at=:e WHERE id = ANY(:ids)"),
                  {"e": NOW - timedelta(seconds=1), "ids": [old_id, new_id]})

    report = run_pass(eng, store, limits, NOW)

    assert report.intents_expired == 2
    assert report.intent_objects == 2
    assert store.list_keys(f"projects/{old_pid}") == [] and store.list_keys(f"projects/{new_pid}") == []
    with eng.connect() as c:
        for intent_id in (old_id, new_id):
            row = c.execute(text("SELECT object_key, object_version, state FROM upload_intents WHERE id=:i"),
                            {"i": intent_id}).one()
            assert (row.state, row.object_version, "@" in row.object_key) == ("expired", None, False)
