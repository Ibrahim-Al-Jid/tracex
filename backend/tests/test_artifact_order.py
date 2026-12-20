"""The artifact listing can be read from either end (IMP-48).

Role 5's intake screen needs the newest artifact without walking every page of an oldest-first list. ``order=newest``
is the same rows from the other end: ordered by creation time and then by version id, both descending, with a keyset
predicate that is the exact mirror of the ascending one. The default is unchanged, and the two orders have their own
cursor scopes, because a cursor carries the sort key of the last row it saw.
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
from tracex.security.session_policy import COOKIE_NAME, csrf_for, hash_token

ORIGIN = "https://localhost"
SECRET = "o" * 40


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
                     load_limits(), store=store)
    with eng.begin() as c:
        account = c.execute(text("INSERT INTO accounts(email) VALUES ('order@x.test') RETURNING id")).scalar_one()
        token = sessions.create_session(c, account, datetime.now(UTC), 3600)
    client = KeyedClient(app, base_url=ORIGIN)
    client.cookies.set(COOKIE_NAME, token)
    headers = {"Origin": ORIGIN, "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(token))}
    yield eng, client, headers
    eng.dispose()


def three_artifacts(eng, client, headers) -> tuple[str, list[str]]:
    """A project with three finalized artifacts, their version ids in the order they were stored."""
    pid = client.post("/v1/projects", json={"name": "order"}, headers=headers).json()["id"]
    aid = client.post(f"/v1/projects/{pid}/assets", json={"identifier": "repo"}, headers=headers).json()["id"]
    for n in range(3):
        data = zip_bytes({f"a{n}.js": b"x"})
        intent = client.post(f"/v1/projects/{pid}/upload-intents", headers=headers,
                             json={"asset_id": aid, "expected_size": len(data),
                                   "expected_digest": hashlib.sha256(data).hexdigest()}).json()
        assert client.put(intent["upload_url"], headers=headers, content=data).status_code == 204
        assert client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers,
                           json={"intent_id": intent["id"]}).status_code == 201
    with eng.begin() as c:
        ids = [str(row[0]) for row in c.execute(
            text("SELECT id FROM artifact_versions ORDER BY created_at, id")).all()]
    return pid, ids


def versions(answer) -> list[str]:
    assert answer.status_code == 200, answer.text
    return [item["artifact_version_id"] for item in answer.json()["items"]]


def test_the_default_order_is_unchanged(env) -> None:
    eng, client, headers = env
    pid, ids = three_artifacts(eng, client, headers)

    assert versions(client.get(f"/v1/projects/{pid}/artifacts", headers=headers)) == ids
    assert versions(client.get(f"/v1/projects/{pid}/artifacts?order=oldest", headers=headers)) == ids


def test_newest_is_the_mirror_of_oldest(env) -> None:
    eng, client, headers = env
    pid, ids = three_artifacts(eng, client, headers)

    assert versions(client.get(f"/v1/projects/{pid}/artifacts?order=newest", headers=headers)) == list(reversed(ids))
    # limit=1 with newest is the bounded read the intake screen asked for.
    assert versions(client.get(f"/v1/projects/{pid}/artifacts?order=newest&limit=1", headers=headers)) == ids[-1:]


def test_a_tie_on_the_timestamp_is_broken_by_the_version_id(env) -> None:
    """"Newest" has to be deterministic, so the tie-break is the version id in both directions.

    ``artifact_versions`` is immutable, so the tie is made by inserting two versions with the same ``created_at``
    rather than by updating rows that already exist.
    """
    eng, client, headers = env
    pid, ids = three_artifacts(eng, client, headers)
    tied = datetime(2026, 1, 1, tzinfo=UTC)
    with eng.begin() as c:
        for n in range(2):
            c.execute(text("INSERT INTO artifacts(project_id,asset_id,kind,label) "
                           "SELECT project_id, asset_id, 'zip', :l FROM artifacts WHERE project_id=:p LIMIT 1"),
                      {"l": f"tie-{n}", "p": pid})
            artifact = c.execute(text("SELECT id FROM artifacts WHERE label=:l AND project_id=:p"),
                                 {"l": f"tie-{n}", "p": pid}).scalar_one()
            c.execute(text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,"
                           "size_bytes,provenance,created_at) VALUES (:p,:a,:k,:v,:d,1,'{}',:t)"),
                      {"p": pid, "a": artifact, "k": f"projects/{pid}/artifacts/tie-{n}.zip", "v": "v",
                       "d": "0" * 64, "t": tied})
        tied_ids = [str(row[0]) for row in c.execute(
            text("SELECT id FROM artifact_versions WHERE created_at=:t"), {"t": tied}).all()]

    newest = versions(client.get(f"/v1/projects/{pid}/artifacts?order=newest", headers=headers))
    oldest = versions(client.get(f"/v1/projects/{pid}/artifacts", headers=headers))

    assert len(tied_ids) == 2
    # The tied pair is the oldest thing in the project, so it sits at the far end of the newest order.
    assert newest[-2:] == sorted(tied_ids, reverse=True), "the newer of two equal timestamps is the higher version id"
    assert oldest[:2] == sorted(tied_ids), "and the older end reads them the other way round"
    assert newest[:-2] == list(reversed(ids))
    assert oldest[2:] == ids


def test_a_cursor_from_one_order_is_refused_by_the_other(env) -> None:
    eng, client, headers = env
    pid, ids = three_artifacts(eng, client, headers)
    first = client.get(f"/v1/projects/{pid}/artifacts?limit=1", headers=headers).json()["next_cursor"]
    assert first

    crossed = client.get(f"/v1/projects/{pid}/artifacts?order=newest&cursor={first}", headers=headers)

    assert crossed.status_code == 400, crossed.text
    assert crossed.json().get("code") == "invalid_cursor"
    # And the cursor it came from still works in its own order.
    assert versions(client.get(f"/v1/projects/{pid}/artifacts?limit=1&cursor={first}", headers=headers)) == ids[1:2]


def test_a_cursor_walks_the_newest_order_too(env) -> None:
    eng, client, headers = env
    pid, ids = three_artifacts(eng, client, headers)
    page = client.get(f"/v1/projects/{pid}/artifacts?order=newest&limit=1", headers=headers).json()

    rest = client.get(f"/v1/projects/{pid}/artifacts?order=newest&limit=1&cursor={page['next_cursor']}",
                      headers=headers)

    assert [item["artifact_version_id"] for item in page["items"]] == ids[-1:]
    assert versions(rest) == ids[-2:-1]
