"""The order finalize does its work in: the stored bytes are read and validated before any artifact row is written.

A rejected archive closes its intent in the same transaction as the check that rejected it, and the error asks the
transaction to commit (``CommitOnError``). So a finalize that wrote the artifact rows first would commit a row for an
archive nobody validated. Row counts alone cannot show that: they are also zero if the writes happen and roll back for
another reason. This test records the calls and the statements, in order, and reads the order back.
"""
from __future__ import annotations

import hashlib

import pytest
from alembic import command
from pydantic import SecretStr
from sqlalchemy import create_engine, event, text
from tests.conftest import alembic_config
from tests.helpers import KeyedClient
from tests.test_foundation_units import NOW
from tests.test_upload_hardening import ORIGIN, SECRET, project_with_asset, start_upload, zip_bytes

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.infrastructure.storage.objects import LocalObjectStore, StoredObject
from tracex.modules.identity import sessions
from tracex.security.session_policy import COOKIE_NAME, csrf_for, hash_token

WATCHED = ("artifacts", "artifact_versions", "upload_intents")


class RecordingStore:
    """Delegates to the real store and records the calls that move bytes."""

    def __init__(self, inner, events: list[str]) -> None:
        self.inner, self.events = inner, events

    def put(self, key: str, data: bytes) -> StoredObject:
        self.events.append("store.put")
        return self.inner.put(key, data)

    def put_stream(self, key, source) -> StoredObject:
        self.events.append("store.put_stream")
        return self.inner.put_stream(key, source)

    def get(self, key: str, version: str) -> bytes:
        self.events.append("store.get")
        return self.inner.get(key, version)

    def get_verified(self, key: str, version: str, expected_digest: str) -> bytes:
        self.events.append("store.get_verified")
        return self.inner.get_verified(key, version, expected_digest)

    def head(self, key: str, version: str) -> StoredObject:
        return self.inner.head(key, version)

    def delete_all_versions(self, key: str) -> int:
        self.events.append("store.delete_all_versions")
        return self.inner.delete_all_versions(key)

    def list_keys(self, prefix: str) -> list[str]:
        return self.inner.list_keys(prefix)


def watched(statement: str) -> str | None:
    """A label for the statements this test cares about, and nothing for the rest."""
    words = statement.split()
    if len(words) < 2:
        return None
    verb, table = words[0].lower(), ""
    for i, word in enumerate(words[:-1]):
        if word.upper() in ("FROM", "INTO", "UPDATE"):
            table = words[i + 1].lower().split("(")[0].strip('"')
            break
    return f"{verb} {table}" if table in WATCHED else None


@pytest.fixture()
def env(fresh_db_url, tmp_path):
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    events: list[str] = []

    def before_cursor_execute(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        label = watched(statement)
        if label:
            events.append(label)

    event.listen(eng, "before_cursor_execute", before_cursor_execute)
    store = RecordingStore(LocalObjectStore(tmp_path / "obj"), events)
    app = create_app(eng, Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                                   secret_store_dir=tmp_path / "sec", object_store_dir=tmp_path / "obj"),
                     load_limits(), clock=lambda: NOW, store=store)

    def login(subject: str):
        with eng.begin() as c:
            acc = c.execute(text("INSERT INTO accounts(email) VALUES (:s || '@x.test') RETURNING id"),
                            {"s": subject}).scalar_one()
            token = sessions.create_session(c, acc, NOW, 3600)
        client = KeyedClient(app, base_url=ORIGIN)
        client.cookies.set(COOKIE_NAME, token)
        return client, {"Origin": ORIGIN, "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(token))}

    yield eng, events, login
    eng.dispose()


def test_finalize_reads_the_stored_bytes_before_it_writes_an_artifact(env) -> None:
    _, events, login = env
    client, headers = login("a")
    pid, aid = project_with_asset(client, headers)
    data = zip_bytes({"a.js": b"x"})
    intent_id = start_upload(client, headers, pid, aid, data)

    events.clear()
    final = client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers, json={"intent_id": intent_id})
    assert final.status_code == 201, final.text
    assert events == ["select upload_intents", "store.get_verified", "insert artifacts", "insert artifact_versions",
                      "update upload_intents"]


def test_a_rejected_archive_never_writes_an_artifact(env) -> None:
    """The rejection commits the intent's new state, so an artifact written before the check would be committed too."""
    eng, events, login = env
    client, headers = login("a")
    pid, aid = project_with_asset(client, headers)
    data = zip_bytes({"../escape.js": b"x"})
    intent_id = start_upload(client, headers, pid, aid, data)

    events.clear()
    final = client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers, json={"intent_id": intent_id})
    assert final.status_code == 422 and final.json()["message"] == "Archive rejected: unsafe_path"
    assert events == ["select upload_intents", "store.get_verified", "update upload_intents"]  # read, then close; no insert
    with eng.connect() as c:
        assert c.execute(text("SELECT state FROM upload_intents WHERE id=:i"), {"i": intent_id}).scalar_one() == "rejected"
        assert c.execute(text("SELECT count(*) FROM artifacts")).scalar_one() == 0


def test_the_bytes_are_read_once_and_their_digest_is_the_stored_one(env) -> None:
    """Digest pinning: the artifact records the digest of the bytes read back, not the one the intent declared."""
    eng, events, login = env
    client, headers = login("a")
    pid, aid = project_with_asset(client, headers)
    data = zip_bytes({"a.js": b"x"})
    intent_id = start_upload(client, headers, pid, aid, data)
    events.clear()
    assert client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers,
                       json={"intent_id": intent_id}).status_code == 201
    assert events.count("store.get_verified") == 1
    with eng.connect() as c:
        assert c.execute(text("SELECT digest FROM artifact_versions")).scalar_one() == hashlib.sha256(data).hexdigest()
