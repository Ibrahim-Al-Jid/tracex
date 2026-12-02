"""Concurrent API requests against real PostgreSQL: no duplicates, no 500s, limits hold."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import text
from tests.helpers import KeyedClient
from tests.test_api_flow import ORIGIN, env, setup_project, upload, zip_bytes  # noqa: F401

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


def count(eng, sql):
    with eng.connect() as c:
        return c.execute(text(sql)).scalar_one()


def test_same_idempotency_key_creates_one_scan(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    hk = {**h, "Idempotency-Key": "key-race-0001"}
    rs = fan(lambda c: c.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers=hk), clients(cl))
    codes = sorted(r.status_code for r in rs)
    # One write, and every other identical retry replays it (ADR-025), so all of them are 202.
    assert set(codes) == {202}, codes
    assert sum(1 for r in rs if "Idempotency-Replayed" in r.headers) == N - 1
    assert count(eng, "SELECT count(*) FROM reviews") == 1
    assert count(eng, "SELECT count(*) FROM review_runs") == 1
    assert count(eng, "SELECT count(*) FROM jobs") == 1


def test_parallel_scans_respect_active_limit(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    cs = clients(cl)
    rs = fan(lambda ic: ic[1].post(f"/v1/projects/{pid}/scans", json={"asset_id": aid},
                                   headers={**h, "Idempotency-Key": f"key-limit-{ic[0]:04d}"}), list(enumerate(cs)))
    assert all(r.status_code in (202, 429) for r in rs), [r.status_code for r in rs]
    from tracex.core.limits import load_limits
    cap = load_limits().active_reviews_per_account
    assert count(eng, "SELECT count(*) FROM review_runs") <= cap


def test_concurrent_finalize_is_single_winner(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    aid = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": "repo"}, headers=h).json()["id"]
    import hashlib
    data = zip_bytes({"a.js": b"1"})
    r = cl.post(f"/v1/projects/{pid}/upload-intents", headers=h,
                json={"asset_id": aid, "expected_size": len(data), "expected_digest": hashlib.sha256(data).hexdigest()}).json()
    assert cl.put(r["upload_url"], headers=h, content=data).status_code == 204
    rs = fan(lambda c: c.post(f"/v1/projects/{pid}/artifacts/finalize", headers=h, json={"intent_id": r["id"]}), clients(cl))
    codes = sorted(x.status_code for x in rs)
    assert codes.count(201) == 1 and set(codes) <= {201, 409}, codes
    assert count(eng, "SELECT count(*) FROM artifact_versions") == 1


def test_concurrent_cancel_is_single_winner(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    sid = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers={**h, "Idempotency-Key": "key-cancel-01"}).json()["scan_id"]
    rs = fan(lambda c: c.post(f"/v1/projects/{pid}/scans/{sid}/cancel", headers=h), clients(cl))
    codes = sorted(x.status_code for x in rs)
    assert codes.count(202) == 1 and set(codes) <= {202, 409}, codes
    assert count(eng, "SELECT count(*) FROM audit_events WHERE event_type='scan.cancel'") == 1


def test_same_key_creates_one_project(env):  # noqa: F811
    """Project creation is one of the mutations the foundation left without a race test (known-gaps)."""
    eng, _, login = env
    cl, h = login("a")
    hk = {**h, "Idempotency-Key": "key-project-race"}
    rs = fan(lambda c: c.post("/v1/projects", json={"name": "p"}, headers=hk), clients(cl))
    codes = sorted(r.status_code for r in rs)
    assert set(codes) == {201}, codes
    assert len({r.json()["id"] for r in rs}) == 1
    assert count(eng, "SELECT count(*) FROM projects") == 1
    assert count(eng, "SELECT count(*) FROM idempotency_records") == 1


def test_same_key_deletes_one_connection(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    cid = cl.post("/v1/model-connections", json={"provider": "fake", "api_key": "TXCANARY-race-key"}, headers=h).json()["id"]
    hk = {**h, "Idempotency-Key": "key-connection-race"}
    rs = fan(lambda c: c.delete(f"/v1/model-connections/{cid}", headers=hk), clients(cl))
    assert {r.status_code for r in rs} == {204}, [r.status_code for r in rs]
    assert count(eng, "SELECT count(*) FROM audit_events WHERE event_type='model_connection.revoke'") == 1
