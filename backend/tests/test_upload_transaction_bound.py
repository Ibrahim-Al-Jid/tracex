"""The upload route holds no database transaction while the body is arriving (ERR-24).

Postgres ends a session that has been idle inside a transaction for longer than
``idle_in_transaction_session_timeout`` (30 s by default, ``infrastructure/database/session.py``). The route used to
open the request's transaction before it read the body, take the intent's row lock, and keep both until the last chunk
had been spooled: a body slower than the bound lost its connection in the middle, the envelope answered 500, and the
upload was gone with nothing recording why. On an ordinary 5 to 10 Mbit/s uplink the 50 MiB archive limit cannot be
reached inside 30 s, so the bound bought roughly 18 to 37 MiB.

The bound here is one second and the body is paced well past it, so the two shapes are told apart by the answer: the
old one fails at the first statement after the body, this one stores the bytes.
"""

from __future__ import annotations

import hashlib
import io
import time
import zipfile
from collections.abc import Iterator

import pytest
from alembic import command
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from tests.conftest import alembic_config
from tests.helpers import KeyedClient

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.infrastructure.database.session import make_engine
from tracex.infrastructure.storage.objects import LocalObjectStore
from tracex.modules.identity import sessions
from tracex.security.session_policy import COOKIE_NAME, csrf_for, hash_token

ORIGIN = "https://localhost"
SECRET = "t" * 40
#: The bound the app runs with, and the pause between two chunks of the body: the pause is deliberately longer than
#: the bound, which is the whole condition the defect needed.
IDLE_BOUND_MS = 1_000
PAUSE_SECONDS = 1.4


def zip_bytes(files: dict[str, bytes]) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for name, body in files.items():
            z.writestr(zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0)), body)
    return b.getvalue()


def paced(data: bytes, pieces: int = 3) -> Iterator[bytes]:
    """The body as a slow client sends it: one piece, a pause longer than the bound, the next piece."""
    step = max(1, len(data) // pieces)
    for start in range(0, len(data), step):
        yield data[start:start + step]
        time.sleep(PAUSE_SECONDS)


@pytest.fixture()
def env(fresh_db_url, tmp_path):
    command.upgrade(alembic_config(fresh_db_url), "head")
    # The app's own engine, built with a one-second idle-in-transaction bound instead of the 30-second default.
    eng = make_engine(fresh_db_url, idle_in_transaction_timeout_ms=IDLE_BOUND_MS)
    store = LocalObjectStore(tmp_path / "obj")
    app = create_app(eng, Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                                   secret_store_dir=tmp_path / "sec", object_store_dir=tmp_path / "obj"),
                     load_limits(), store=store)
    with create_engine(fresh_db_url).begin() as c:
        account = c.execute(text("INSERT INTO accounts(email) VALUES ('slow@x.test') RETURNING id")).scalar_one()
        token = sessions.create_session(c, account, _now(), 3600)
    client = KeyedClient(app, base_url=ORIGIN)
    client.cookies.set(COOKIE_NAME, token)
    headers = {"Origin": ORIGIN, "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(token))}
    yield client, headers, store
    eng.dispose()


def _now():
    from datetime import UTC, datetime
    return datetime.now(UTC)


def test_a_body_slower_than_the_idle_bound_is_stored(env) -> None:
    client, headers, store = env
    pid = client.post("/v1/projects", json={"name": "slow"}, headers=headers).json()["id"]
    aid = client.post(f"/v1/projects/{pid}/assets", json={"identifier": "repo"}, headers=headers).json()["id"]
    data = zip_bytes({"a.js": b"x=1", "b.js": b"y=2", "c.js": b"z=3"})
    intent = client.post(f"/v1/projects/{pid}/upload-intents", headers=headers,
                         json={"asset_id": aid, "expected_size": len(data),
                               "expected_digest": hashlib.sha256(data).hexdigest()}).json()

    answer = client.put(intent["upload_url"], headers=headers, content=paced(data))

    assert answer.status_code == 204, answer.text
    stored = store.get(*_object_of(store, pid))
    assert hashlib.sha256(stored).hexdigest() == hashlib.sha256(data).hexdigest()
    final = client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers,
                        json={"intent_id": intent["id"]})
    assert final.status_code == 201, final.text


def _object_of(store: LocalObjectStore, project_id: str) -> tuple[str, str]:
    keys = store.list_keys(f"projects/{project_id}")
    assert len(keys) == 1, keys
    version = next(p.name for p in (store.root / keys[0]).iterdir())
    return keys[0], version


def test_a_second_upload_of_one_intent_finds_the_bytes_the_first_stored(env) -> None:
    """The intent's row is no longer locked across the body, so the write re-reads it under the lock it needs.

    Two uploads of one intent can now be in flight at once. The second must not write a second object, and it must
    answer the same 204: the bytes are immutable once stored, and a retry is not a second upload.
    """
    client, headers, store = env
    pid = client.post("/v1/projects", json={"name": "twice"}, headers=headers).json()["id"]
    aid = client.post(f"/v1/projects/{pid}/assets", json={"identifier": "repo"}, headers=headers).json()["id"]
    data = zip_bytes({"a.js": b"x=1"})
    intent = client.post(f"/v1/projects/{pid}/upload-intents", headers=headers,
                         json={"asset_id": aid, "expected_size": len(data),
                               "expected_digest": hashlib.sha256(data).hexdigest()}).json()

    assert client.put(intent["upload_url"], headers=headers, content=data).status_code == 204
    assert client.put(intent["upload_url"], headers=headers, content=data).status_code == 204

    key = store.list_keys(f"projects/{pid}")
    assert len(key) == 1
    assert len(list((store.root / key[0]).iterdir())) == 1  # one version, not two


def test_a_replayed_upload_is_answered_without_reading_the_body(env) -> None:
    """A retry of a completed upload used to transfer and hash the whole archive again to replay the 204 (IMP-44).

    The body of the retry raises if it is read at all, so the assertion is that the route answered without touching
    it rather than that it was fast.
    """
    client, headers, store = env
    pid = client.post("/v1/projects", json={"name": "replay"}, headers=headers).json()["id"]
    aid = client.post(f"/v1/projects/{pid}/assets", json={"identifier": "repo"}, headers=headers).json()["id"]
    data = zip_bytes({"a.js": b"x=1"})
    intent = client.post(f"/v1/projects/{pid}/upload-intents", headers=headers,
                         json={"asset_id": aid, "expected_size": len(data),
                               "expected_digest": hashlib.sha256(data).hexdigest()}).json()
    key = "replay-key-0001"
    assert client.put(intent["upload_url"], headers={**headers, "Idempotency-Key": key},
                      content=data).status_code == 204
    assert client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers,
                       json={"intent_id": intent["id"]}).status_code == 201

    def never_read():
        raise AssertionError("the retry read the body")
        yield b""  # pragma: no cover - a generator that raises before yielding

    answer = client.put(intent["upload_url"], headers={**headers, "Idempotency-Key": key}, content=never_read())

    assert answer.status_code == 204, answer.text
    assert answer.headers.get("Idempotency-Replayed") == "true"


def test_a_retry_with_a_different_payload_is_still_a_conflict(env) -> None:
    """A pending intent keeps the ordinary path, where the body decides between a replay and a 409."""
    client, headers, store = env
    pid = client.post("/v1/projects", json={"name": "replay-conflict"}, headers=headers).json()["id"]
    aid = client.post(f"/v1/projects/{pid}/assets", json={"identifier": "repo"}, headers=headers).json()["id"]
    data = zip_bytes({"a.js": b"x=1"})
    intent = client.post(f"/v1/projects/{pid}/upload-intents", headers=headers,
                         json={"asset_id": aid, "expected_size": len(data),
                               "expected_digest": hashlib.sha256(data).hexdigest()}).json()
    key = "replay-key-0002"
    assert client.put(intent["upload_url"], headers={**headers, "Idempotency-Key": key},
                      content=data).status_code == 204

    other = zip_bytes({"a.js": b"x=2"})
    answer = client.put(intent["upload_url"], headers={**headers, "Idempotency-Key": key}, content=other)

    assert answer.status_code == 409, answer.text
