"""The upload route never uses one Connection from two threads (IMP-11, UNC-01).

A synchronous SQLAlchemy ``Connection`` is not safe to share between threads, and the route used to create one in a
FastAPI dependency (a threadpool thread) and then run its statements inside ``asyncio.to_thread`` (a different thread).
The use was sequential, so it never failed in practice; the contract was wrong either way, which is why UNC-01 was
carried as a change rather than as a bug report.

What settles it is the assertion the audit asked for: every statement on one ``Connection`` runs in the thread that
created it. The recording is cleared before the upload, and the body is paced so the phases of the request are
separated in time rather than run back to back.
"""

from __future__ import annotations

import hashlib
import io
import threading
import time
import zipfile
from collections.abc import Iterator

import pytest
from alembic import command
from pydantic import SecretStr
from sqlalchemy import create_engine, event, text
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
SECRET = "a" * 40


def zip_bytes(files: dict[str, bytes]) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for name, body in files.items():
            z.writestr(zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0)), body)
    return b.getvalue()


def paced(data: bytes, pieces: int = 2) -> Iterator[bytes]:
    step = max(1, len(data) // pieces)
    for start in range(0, len(data), step):
        yield data[start:start + step]
        time.sleep(0.15)


@pytest.fixture()
def env(fresh_db_url, tmp_path):
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = make_engine(fresh_db_url)
    store = LocalObjectStore(tmp_path / "obj")
    app = create_app(eng, Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                                   secret_store_dir=tmp_path / "sec", object_store_dir=tmp_path / "obj"),
                     load_limits(), store=store)
    from datetime import UTC, datetime
    with create_engine(fresh_db_url).begin() as c:
        account = c.execute(text("INSERT INTO accounts(email) VALUES ('threads@x.test') RETURNING id")).scalar_one()
        token = sessions.create_session(c, account, datetime.now(UTC), 3600)
    client = KeyedClient(app, base_url=ORIGIN)
    client.cookies.set(COOKIE_NAME, token)
    headers = {"Origin": ORIGIN, "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(token))}
    yield eng, client, headers
    eng.dispose()


def test_every_connection_is_used_by_the_thread_that_opened_it(env) -> None:
    eng, client, headers = env
    pid = client.post("/v1/projects", json={"name": "threads"}, headers=headers).json()["id"]
    aid = client.post(f"/v1/projects/{pid}/assets", json={"identifier": "repo"}, headers=headers).json()["id"]
    data = zip_bytes({"a.js": b"x=1"})
    intent = client.post(f"/v1/projects/{pid}/upload-intents", headers=headers,
                         json={"asset_id": aid, "expected_size": len(data),
                               "expected_digest": hashlib.sha256(data).hexdigest()}).json()

    opening_thread: dict[int, int] = {}
    violations: list[str] = []

    def record(conn, _cursor, statement, _params, _context, _many):  # noqa: ANN001
        thread = threading.get_ident()
        if opening_thread.setdefault(id(conn), thread) != thread:
            violations.append(f"{statement.split()[0].upper()} on a connection opened in another thread")

    event.listen(eng, "before_cursor_execute", record)
    try:
        answer = client.put(intent["upload_url"], headers=headers, content=paced(data))
    finally:
        event.remove(eng, "before_cursor_execute", record)

    assert answer.status_code == 204, answer.text
    assert violations == []
    assert client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers,
                       json={"intent_id": intent["id"]}).status_code == 201
