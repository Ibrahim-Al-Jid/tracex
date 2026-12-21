"""An upload intent's stored reference is two values, and both shapes are read (IMP-52).

``upload_intents.object_version`` holds the version the put produced. Rows written before 0045 carry it packed into
``object_key`` as ``key@version`` instead, so every reader accepts both: the ingestion path that stores and finalizes,
and the maintenance sweep that reclaims bytes. The column wins when it is set, which is the precedence 0045's split
applies to the rows it moves.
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


def put(env, pid: str, intent_id: str, data: bytes) -> None:
    _eng, _store, client, headers = env
    assert client.put(f"/v1/projects/{pid}/upload-intents/{intent_id}/content", headers=headers,
                      content=data).status_code == 204


def row(eng, intent_id: str):  # type: ignore[no-untyped-def]
    """The stored reference as the database holds it, read straight from the row rather than through a helper."""
    with eng.connect() as c:
        return c.execute(text("SELECT object_key, object_version FROM upload_intents WHERE id=:i"),
                         {"i": intent_id}).one()


def pack_legacy(eng, intent_id: str) -> str:  # type: ignore[no-untyped-def]
    """Rewrite a row into the shape 0045 moved out of: the version packed into the key, the column null."""
    with eng.begin() as c:
        held = c.execute(text("SELECT object_key, object_version FROM upload_intents WHERE id=:i"),
                         {"i": intent_id}).one()
        c.execute(text("UPDATE upload_intents SET object_key=:k, object_version=NULL WHERE id=:i"),
                  {"k": f"{held.object_key}@{held.object_version}", "i": intent_id})
    return str(held.object_version)


def test_the_helper_reads_both_shapes() -> None:
    assert stored_ref("projects/p/uploads/i.zip@abc", None) == stored_ref("projects/p/uploads/i.zip", "abc")
    assert stored_ref("projects/p/uploads/i.zip", None).version is None
    assert stored_ref("projects/p/uploads/i.zip", "v").key == "projects/p/uploads/i.zip"


def test_a_new_upload_writes_the_version_in_its_own_column(env) -> None:
    """The row the real writer stores carries a plain key and the version in the column, and the pair addresses the bytes."""
    eng, store, client, headers = env
    pid, _aid, intent_id, data = start(env)
    put(env, pid, intent_id, data)

    held = row(eng, intent_id)
    assert "@" not in held.object_key
    assert held.object_version and "@" not in held.object_version
    # The two values are the stored object, so a reader that has the row needs nothing else to find the bytes.
    assert (store.root / held.object_key / held.object_version).is_file()

    assert client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers,
                       json={"intent_id": intent_id}).status_code == 201


def test_a_legacy_packed_row_still_finalizes(env) -> None:
    """A row written before 0045 carries key@version and a null column, and still reads."""
    eng, store, client, headers = env
    pid, _aid, intent_id, data = start(env, "legacy")
    put(env, pid, intent_id, data)
    pack_legacy(eng, intent_id)

    assert client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers,
                       json={"intent_id": intent_id}).status_code == 201


def test_a_row_that_carries_both_reads_the_column(env) -> None:
    """The column wins over a packed suffix: the row's own column names the bytes that exist."""
    eng, store, client, headers = env
    pid, _aid, intent_id, data = start(env, "mixed")
    put(env, pid, intent_id, data)
    held = row(eng, intent_id)
    with eng.begin() as c:
        # A key packed with a version that is not the stored one, while the column still names the bytes that exist.
        c.execute(text("UPDATE upload_intents SET object_key=:k WHERE id=:i"),
                  {"k": f"{held.object_key}@not-the-stored-version", "i": intent_id})

    assert client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers,
                       json={"intent_id": intent_id}).status_code == 201


def test_the_sweep_reclaims_bytes_from_either_shape(env) -> None:
    eng, store, client, headers = env
    limits = load_limits()
    column_pid, _a1, column_id, column_data = start(env, "column")
    legacy_pid, _a2, legacy_id, legacy_data = start(env, "legacy")
    mixed_pid, _a3, mixed_id, mixed_data = start(env, "mixed")
    for pid, intent_id, data in ((column_pid, column_id, column_data), (legacy_pid, legacy_id, legacy_data),
                                 (mixed_pid, mixed_id, mixed_data)):
        put(env, pid, intent_id, data)
    pack_legacy(eng, legacy_id)
    with eng.begin() as c:
        held = c.execute(text("SELECT object_key FROM upload_intents WHERE id=:i"), {"i": mixed_id}).one()
        c.execute(text("UPDATE upload_intents SET object_key=:k WHERE id=:i"),
                  {"k": f"{held.object_key}@also-packed", "i": mixed_id})
        c.execute(text("UPDATE upload_intents SET expires_at=:e WHERE id = ANY(:ids)"),
                  {"e": NOW - timedelta(seconds=1), "ids": [column_id, legacy_id, mixed_id]})

    report = run_pass(eng, store, limits, NOW)

    assert report.intents_expired == 3
    assert report.intent_objects == 3
    for pid in (column_pid, legacy_pid, mixed_pid):
        assert store.list_keys(f"projects/{pid}") == []
    with eng.connect() as c:
        for intent_id in (column_id, legacy_id, mixed_id):
            held = c.execute(text("SELECT object_key, object_version, state FROM upload_intents WHERE id=:i"),
                             {"i": intent_id}).one()
            # Every shape ends as the one the writer produces: a plain key with no version, because the bytes are gone.
            assert (held.state, held.object_version, "@" in held.object_key) == ("expired", None, False)
