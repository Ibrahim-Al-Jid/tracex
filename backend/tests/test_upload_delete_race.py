"""Two requests that arrive at the same moment: the upload content PUT, and the project delete.

Each test pins an order rather than a row count. The upload is serialised by the intent row lock
(``ingestion.find_intent`` reads ``FOR UPDATE``), so the second PUT waits for the first, then sees the stored
object key and answers 204 without writing a second version. The delete is serialised by making the state change
conditional on ``active``, so the second delete waits, finds nothing left to change and answers the 404 every
project-scoped route gives once access is revoked. One version stored, one delete recorded, one audit entry.
"""
from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import text
from tests.helpers import KeyedClient
from tests.test_api_flow import ORIGIN, env, zip_bytes  # noqa: F401

from tracex.modules.ingestion.service import stored_ref
from tracex.security.session_policy import COOKIE_NAME

N = 8


def clients(cl, n=N):
    out = []
    for _ in range(n):
        c = KeyedClient(cl.app, base_url=ORIGIN)
        c.cookies.set(COOKIE_NAME, cl.cookies.get(COOKIE_NAME))
        out.append(c)
    return out


def fan(fn, cs):
    with ThreadPoolExecutor(max_workers=len(cs)) as ex:
        return list(ex.map(fn, cs))


def scalar(eng, sql, **params):
    with eng.connect() as c:
        return c.execute(text(sql), params).scalar_one()


def new_project(cl, h):
    pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    aid = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": "repo"}, headers=h).json()["id"]
    return pid, aid


def test_concurrent_content_put_stores_one_version(env):  # noqa: F811
    eng, store, login = env
    cl, h = login("a")
    pid, aid = new_project(cl, h)
    data = zip_bytes({"a.js": b"1"})
    r = cl.post(f"/v1/projects/{pid}/upload-intents", headers=h,
                json={"asset_id": aid, "expected_size": len(data),
                      "expected_digest": hashlib.sha256(data).hexdigest()})
    assert r.status_code == 201, r.text
    intent = r.json()
    # A distinct key per caller: a shared key would be one request replayed, not two writes racing.
    rs = fan(lambda ic: ic[1].put(intent["upload_url"], headers={**h, "Idempotency-Key": f"key-put-{ic[0]:04d}"},
                                  content=data), list(enumerate(clients(cl))))
    assert sorted(x.status_code for x in rs) == [204] * N, [x.status_code for x in rs]
    # The intent points at one version, and that version is the only one in the key's directory: the second PUT
    # found the key already stored and wrote nothing.
    with eng.connect() as c:
        stored = c.execute(text("SELECT object_key, object_version FROM upload_intents WHERE id=CAST(:i AS uuid)"),
                           {"i": intent["id"]}).one()
    ref = stored_ref(stored.object_key, stored.object_version)
    key, version = ref.key, ref.version
    assert key.startswith(f"projects/{pid}/uploads/") and version, stored
    versions = sorted(p.name for p in (store.root / key).iterdir() if not p.name.startswith(".tmp-"))
    assert versions == [version], versions
    fin = cl.post(f"/v1/projects/{pid}/artifacts/finalize", headers=h, json={"intent_id": intent["id"]})
    assert fin.status_code == 201, fin.text
    assert scalar(eng, "SELECT count(*) FROM artifact_versions") == 1


def test_concurrent_delete_is_single_winner(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    pid, _ = new_project(cl, h)
    rs = fan(lambda ic: ic[1].delete(f"/v1/projects/{pid}",
                                     headers={**h, "Idempotency-Key": f"key-del-{ic[0]:04d}"}),
             list(enumerate(clients(cl))))
    codes = sorted(x.status_code for x in rs)
    # One caller moves the project out of `active`; the rest find it already gone and get the 404 every
    # project-scoped route gives from that moment. A retry with the *same* key replays the 202 instead.
    assert codes.count(202) == 1, codes
    assert set(codes) <= {202, 404}, codes
    assert scalar(eng, "SELECT count(*) FROM projects WHERE id=CAST(:p AS uuid) AND state='deleting'", p=pid) == 1
    assert scalar(eng, "SELECT count(*) FROM audit_events WHERE event_type='project.delete'") == 1
    assert scalar(eng, "SELECT count(*) FROM idempotency_records WHERE action='project.delete'") == 1
