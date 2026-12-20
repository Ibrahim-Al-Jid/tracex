"""Both shapes of an upload intent's stored reference are read (IMP-52).

``upload_intents.object_version`` exists as a column before anything writes it, and nothing backfills the rows that
carry the version packed into ``object_key`` as ``key@version``. A later writer will put the version in the column
instead, so two shapes have to be readable at once and every reader accepts both: the ingestion path that stores and
finalizes, and the maintenance sweep that reclaims bytes. This code still writes the packed shape; the split shape is
what a row will look like once that writer lands.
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


def split_row(eng, intent_id: str) -> str:
    """Rewrite a packed row into the split shape a later writer produces, and return the version it moved."""
    with eng.begin() as c:
        row = c.execute(text("SELECT object_key FROM upload_intents WHERE id=:i"), {"i": intent_id}).one()
        key, _, version = str(row.object_key).partition("@")
        c.execute(text("UPDATE upload_intents SET object_key=:k, object_version=:v WHERE id=:i"),
                  {"k": key, "v": version, "i": intent_id})
    return version


def test_the_helper_reads_both_shapes() -> None:
    assert stored_ref("projects/p/uploads/i.zip@abc", None) == stored_ref("projects/p/uploads/i.zip", "abc")
    assert stored_ref("projects/p/uploads/i.zip", None).version is None
    assert stored_ref("projects/p/uploads/i.zip", "v").key == "projects/p/uploads/i.zip"


def test_a_new_upload_still_writes_the_packed_key(env) -> None:
    """The writer is unchanged: the version goes into the key and the column stays null."""
    eng, store, client, headers = env
    pid, _aid, intent_id, data = start(env)
    assert client.put(f"/v1/projects/{pid}/upload-intents/{intent_id}/content", headers=headers,
                      content=data).status_code == 204

    with eng.connect() as c:
        row = c.execute(text("SELECT object_key, object_version FROM upload_intents WHERE id=:i"),
                        {"i": intent_id}).one()
    assert "@" in row.object_key
    assert row.object_version is None

    assert client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers,
                       json={"intent_id": intent_id}).status_code == 201


def test_a_row_in_the_split_shape_still_finalizes(env) -> None:
    """The shape a later writer produces: a plain key with the version in the column."""
    eng, store, client, headers = env
    pid, _aid, intent_id, data = start(env, "split-shape")
    assert client.put(f"/v1/projects/{pid}/upload-intents/{intent_id}/content", headers=headers,
                      content=data).status_code == 204
    assert split_row(eng, intent_id)

    assert client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers,
                       json={"intent_id": intent_id}).status_code == 201


def test_the_sweep_reclaims_bytes_from_either_shape(env) -> None:
    eng, store, client, headers = env
    limits = load_limits()
    old_pid, _a1, old_id, old_data = start(env, "packed")
    new_pid, _a2, new_id, new_data = start(env, "split")
    for pid, intent_id, data in ((old_pid, old_id, old_data), (new_pid, new_id, new_data)):
        assert client.put(f"/v1/projects/{pid}/upload-intents/{intent_id}/content", headers=headers,
                          content=data).status_code == 204
    split_version = split_row(eng, new_id)
    assert split_version
    with eng.begin() as c:
        c.execute(text("UPDATE upload_intents SET expires_at=:e WHERE id = ANY(:ids)"),
                  {"e": NOW - timedelta(seconds=1), "ids": [old_id, new_id]})

    report = run_pass(eng, store, limits, NOW)

    assert report.intents_expired == 2
    assert report.intent_objects == 2
    assert store.list_keys(f"projects/{old_pid}") == [] and store.list_keys(f"projects/{new_pid}") == []
    with eng.connect() as c:
        packed = c.execute(text("SELECT object_key, object_version, state FROM upload_intents WHERE id=:i"),
                           {"i": old_id}).one()
        split = c.execute(text("SELECT object_key, object_version, state FROM upload_intents WHERE id=:i"),
                          {"i": new_id}).one()
    # The packed row loses the version with the bytes; the split row keeps its column, which this code does not write.
    assert (packed.state, packed.object_version, "@" in packed.object_key) == ("expired", None, False)
    assert (split.state, split.object_version, "@" in split.object_key) == ("expired", split_version, False)
