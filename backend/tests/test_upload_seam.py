"""The upload path end to end: the route's spool, the store's object, and the row that names them.

Four parts meet on this path and each one is tested on its own: the route streams the body, the spool hashes it while it
rolls to disk, the ingestion service writes it through the store, and finalize reads it back and records the version it
stored. Nothing tested the four together, and the two defects found on this path - a stream that was never closed and a
digest that was taken from the declaration instead of the stored bytes - were both in the joins, not in any one part.

These drive the real routes and then read the object back out of the real store, so the row the review will read and the
bytes it will read are checked against the bytes that were uploaded.
"""

from __future__ import annotations

import hashlib

import pytest
from sqlalchemy import text
from tests.test_api_flow import (
    env,  # noqa: F401  the API world these tests drive
    setup_project,
    zip_bytes,
)


def _version(eng, project_id: str) -> tuple[str, str, str, int]:
    """The object key, version, digest and size the review would read for this project's newest artifact."""
    with eng.connect() as conn:
        row = conn.execute(text(
            "SELECT object_key, object_version, digest, size_bytes FROM artifact_versions "
            "WHERE project_id=:p ORDER BY created_at DESC, id DESC LIMIT 1"), {"p": project_id}).one()
    return row.object_key, row.object_version, row.digest, row.size_bytes


def test_the_bytes_the_review_reads_are_the_bytes_that_were_uploaded(request: pytest.FixtureRequest) -> None:
    """Upload through the routes, then read the stored object back: same bytes, same digest, same size, same project."""
    eng, store, login = request.getfixturevalue("env")
    cl, h = login("upload-seam")
    data = zip_bytes({"README.md": b"hello\n", "src/app.py": b"print('hi')\n"})
    pid, _aid, _iid, fin = setup_project(cl, h, data)
    assert fin.status_code == 201, fin.text

    key, version, digest, size = _version(eng, pid)
    stored = store.get(key, version)
    assert stored == data, "the stored object is not the uploaded body"
    assert hashlib.sha256(stored).hexdigest() == digest, "the recorded digest is not the digest of the stored bytes"
    assert digest == hashlib.sha256(data).hexdigest()
    assert size == len(data)
    assert key.startswith(f"projects/{pid}/"), f"the object was stored outside the project's prefix: {key}"


def test_the_same_archive_uploaded_twice_reads_one_object(request: pytest.FixtureRequest) -> None:
    """A second upload of the same bytes reuses the first object instead of writing a second copy of it."""
    eng, store, login = request.getfixturevalue("env")
    cl, h = login("upload-reuse")
    data = zip_bytes({"README.md": b"same\n"})
    pid, aid, _iid, first = setup_project(cl, h, data)
    assert first.status_code == 201, first.text
    key, version, digest, _size = _version(eng, pid)

    r = cl.post(f"/v1/projects/{pid}/upload-intents", headers=h,
                json={"asset_id": aid, "expected_size": len(data),
                      "expected_digest": hashlib.sha256(data).hexdigest()})
    assert r.status_code == 201, r.text
    iid = r.json()["id"]
    assert cl.put(r.json()["upload_url"], headers=h, content=data).status_code == 204
    second = cl.post(f"/v1/projects/{pid}/artifacts/finalize", headers=h, json={"intent_id": iid})
    assert second.status_code == 201, second.text
    assert second.json()["reused"] is True, "the second upload of the same bytes stored a new object"

    again = _version(eng, pid)
    assert again[:3] == (key, version, digest), "the reused artifact names a different object"
    assert store.get(*again[:2]) == data
