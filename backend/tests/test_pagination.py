"""A1: cursor pagination on every list endpoint (Blueprint 03: cursor pagination with bounded page sizes)."""
from __future__ import annotations

import base64
import hashlib

import pytest
from sqlalchemy import text
from tests.test_api_flow import env, upload, zip_bytes  # noqa: F401

from tracex.core.limits import load_limits
from tracex.core.pagination import decode_cursor, encode_cursor


def walk(cl, path, size=2, extra=""):
    """Follow next_cursor to the end. Returns (items, number of pages)."""
    items, pages, cursor = [], 0, None
    while True:
        url = f"{path}?limit={size}{extra}" + (f"&cursor={cursor}" if cursor else "")
        r = cl.get(url)
        assert r.status_code == 200, r.text
        body = r.json()
        assert set(body) >= {"items", "next_cursor"} and "offset" not in body
        assert len(body["items"]) <= size
        items += body["items"]
        pages += 1
        cursor = body["next_cursor"]
        if cursor is None:
            return items, pages
        assert pages < 100


def test_cursor_roundtrip_and_tamper_detection():
    secret = b"s" * 40
    cur = encode_cursor(secret, "projects:1", ["2026-01-01T00:00:00+00:00", "abc"])
    assert decode_cursor(secret, "projects:1", cur, 2) == ["2026-01-01T00:00:00+00:00", "abc"]
    from tracex.core.errors import Malformed
    for bad in (cur[:-2] + "AA", "", "!!!", base64.urlsafe_b64encode(b"x" * 40).decode()):
        with pytest.raises(Malformed):
            decode_cursor(secret, "projects:1", bad, 2)
    with pytest.raises(Malformed):  # another list or another owner
        decode_cursor(secret, "projects:2", cur, 2)
    with pytest.raises(Malformed):  # wrong key shape for this list
        decode_cursor(secret, "projects:1", cur, 3)
    with pytest.raises(Malformed):  # signed by another secret
        decode_cursor(b"t" * 40, "projects:1", cur, 2)


def test_projects_walk_has_no_gaps_or_duplicates(env):  # noqa: F811
    _, _, login = env
    cl, h = login("a")
    ids = [cl.post("/v1/projects", json={"name": f"p{i}"}, headers=h).json()["id"] for i in range(7)]
    items, pages = walk(cl, "/v1/projects", 3)
    assert [i["id"] for i in items] == ids and pages == 3
    items, pages = walk(cl, "/v1/projects", 7)  # exact multiple: the last page has no cursor
    assert len(items) == 7 and pages == 1


def test_new_rows_during_a_walk_are_neither_repeated_nor_break_it(env):  # noqa: F811
    _, _, login = env
    cl, h = login("a")
    first = [cl.post("/v1/projects", json={"name": f"p{i}"}, headers=h).json()["id"] for i in range(4)]
    page1 = cl.get("/v1/projects?limit=2").json()
    late = cl.post("/v1/projects", json={"name": "late"}, headers=h).json()["id"]
    page2 = cl.get(f"/v1/projects?limit=2&cursor={page1['next_cursor']}").json()
    page3 = cl.get(f"/v1/projects?limit=2&cursor={page2['next_cursor']}").json()
    seen = [i["id"] for p in (page1, page2, page3) for i in p["items"]]
    assert seen == first + [late] and page3["next_cursor"] is None  # offset paging would have repeated one


def test_rows_sharing_a_timestamp_page_correctly(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    with eng.begin() as c:  # one transaction: every row gets the same created_at, so only the id breaks ties
        for i in range(9):
            c.execute(text("INSERT INTO assets(project_id,kind,identifier) VALUES (:p,'source',:i)"), {"p": pid, "i": f"a{i}"})
    items, _ = walk(cl, f"/v1/projects/{pid}/assets", 2)
    assert sorted(i["identifier"] for i in items) == [f"a{i}" for i in range(9)] and len({i["id"] for i in items}) == 9


def test_limit_is_bounded_and_validated(env):  # noqa: F811
    _, _, login = env
    cl, h = login("a")
    for i in range(3):
        cl.post("/v1/projects", json={"name": f"p{i}"}, headers=h)
    assert cl.get("/v1/projects?limit=0").status_code == 422
    assert cl.get("/v1/projects?limit=-1").status_code == 422
    assert cl.get("/v1/projects?limit=abc").status_code == 422
    big = cl.get("/v1/projects?limit=100000")
    assert big.status_code == 200 and len(big.json()["items"]) == 3  # clamped to page_size_max, not rejected
    assert load_limits().page_size_max == 200
    assert "offset" not in cl.get("/v1/projects?offset=1").json()  # the old parameter is gone
    assert len(cl.get("/v1/projects?offset=1").json()["items"]) == 3  # and is ignored


def test_bad_foreign_and_cross_list_cursors_are_400(env):  # noqa: F811
    _, _, login = env
    a, ha = login("a")
    b, hb = login("b")
    for i in range(3):
        a.post("/v1/projects", json={"name": f"p{i}"}, headers=ha)
        b.post("/v1/projects", json={"name": f"q{i}"}, headers=hb)
    cur = a.get("/v1/projects?limit=1").json()["next_cursor"]
    for client, url in ((a, "/v1/projects?cursor=garbage"), (b, f"/v1/projects?cursor={cur}"),
                        (a, f"/v1/model-connections?cursor={cur}")):
        r = client.get(url)
        assert r.status_code == 400 and r.json()["code"] == "invalid_cursor"
        assert set(r.json()) == {"code", "message", "request_id", "retryable"}


def test_model_connections_paginate(env):  # noqa: F811
    _, _, login = env
    cl, h = login("a")
    ids = [cl.post("/v1/model-connections", json={"provider": "fake", "api_key": f"key-number-{i}-xxxx"}, headers=h).json()["id"]
           for i in range(5)]
    items, pages = walk(cl, "/v1/model-connections", 2)
    assert [i["id"] for i in items] == ids and pages == 3


def test_artifacts_and_assets_paginate_per_project(env):  # noqa: F811
    _, _, login = env
    cl, h = login("a")
    pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    other = cl.post("/v1/projects", json={"name": "o"}, headers=h).json()["id"]
    aids = [cl.post(f"/v1/projects/{pid}/assets", json={"identifier": f"r{i}"}, headers=h).json()["id"] for i in range(3)]
    cl.post(f"/v1/projects/{other}/assets", json={"identifier": "z"}, headers=h)
    for i, aid in enumerate(aids):
        _, fin = upload(cl, h, pid, aid, zip_bytes({f"f{i}.js": f"{i}".encode()}))
        assert fin.status_code == 201
    items, pages = walk(cl, f"/v1/projects/{pid}/artifacts", 2)
    assert [i["asset_id"] for i in items] == aids and pages == 2
    items, _ = walk(cl, f"/v1/projects/{pid}/assets", 2)
    assert [i["id"] for i in items] == aids
    cur = cl.get(f"/v1/projects/{pid}/assets?limit=1").json()["next_cursor"]
    assert cl.get(f"/v1/projects/{other}/assets?cursor={cur}").status_code == 400  # cursors are project-bound


def _run(eng, pid, aid, n_findings):
    """Insert a completed review with findings and evidence directly, bypassing the worker."""
    with eng.begin() as c:
        art = c.execute(text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,'zip','x') RETURNING id"),
                        {"p": pid, "a": aid}).scalar_one()
        av = c.execute(text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
                            "VALUES (:p,:a,'k','v1',:d,10) RETURNING id"), {"p": pid, "a": art, "d": "b" * 64}).scalar_one()
        acc = c.execute(text("SELECT account_id FROM projects WHERE id=:p"), {"p": pid}).scalar_one()
        rid = c.execute(text("INSERT INTO reviews(project_id,request_digest,idempotency_key,requested_by) "
                             "VALUES (:p,'d','idem-key-pagination',:a) RETURNING id"), {"p": pid, "a": acc}).scalar_one()
        run = c.execute(text("INSERT INTO review_runs(project_id,review_id,state,ended_at) VALUES (:p,:r,'completed',now()) RETURNING id"),
                        {"p": pid, "r": rid}).scalar_one()
        scope = c.execute(text("INSERT INTO run_scopes(project_id,run_id,asset_id) VALUES (:p,:r,:a) RETURNING id"),
                          {"p": pid, "r": run, "a": aid}).scalar_one()
        for i in range(n_findings):
            f = c.execute(text("INSERT INTO findings(project_id,fingerprint_version,fingerprint,weakness_id) "
                               "VALUES (:p,1,:f,:w) RETURNING id"),
                          {"p": pid, "f": hashlib.sha256(str(i).encode()).hexdigest(), "w": f"WK-00{i % 2 + 1}"}).scalar_one()
            o = c.execute(text("INSERT INTO finding_occurrences(project_id,finding_id,run_id,scope_id,validation_state) "
                               "VALUES (:p,:f,:r,:s,'validated') RETURNING id"),
                          {"p": pid, "f": f, "r": run, "s": scope}).scalar_one()
            e = c.execute(text("INSERT INTO evidence(project_id,run_id,scope_id,artifact_version_id,locator,content_digest,"
                               "provenance,source_kind) "
                               "VALUES (:p,:r,:s,:v,CAST(:l AS jsonb),:d,'{}'::jsonb,'source') RETURNING id"),
                          {"p": pid, "r": run, "s": scope, "v": av, "l": f'{{"file":"f{i}.js","line":{i + 1}}}',
                           "d": "c" * 64}).scalar_one()
            c.execute(text("INSERT INTO finding_evidence(project_id,run_id,occurrence_id,evidence_id,relation) "
                           "VALUES (:p,:r,:o,:e,'supports')"), {"p": pid, "r": run, "o": o, "e": e})
    return str(rid)


def test_scans_findings_and_evidence_paginate(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    aid = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": "repo"}, headers=h).json()["id"]
    scan = _run(eng, pid, aid, 5)
    items, _ = walk(cl, f"/v1/projects/{pid}/scans", 1)
    assert [i["scan_id"] for i in items] == [scan]
    items, pages = walk(cl, f"/v1/projects/{pid}/scans/{scan}/findings", 2)
    assert pages == 3 and len({i["occurrence_id"] for i in items}) == 5
    assert [i["weakness_id"] for i in items] == sorted(i["weakness_id"] for i in items)  # stable (weakness, id) order
    assert all(len(i["evidence"]) == 1 for i in items)
    ev, pages = walk(cl, f"/v1/projects/{pid}/scans/{scan}/evidence", 2)
    assert pages == 3 and len({e["id"] for e in ev}) == 5 and set(ev[0]) == {"id", "locator", "content_digest", "source_kind"}
    one = cl.get(f"/v1/projects/{pid}/scans/{scan}/evidence/{ev[0]['id']}")
    assert one.status_code == 200
    # the export is built from the stored report only: this seeded run has findings but no stored report, so it
    # answers 409 no_report instead of recomputing the findings from live tables
    exp = cl.get(f"/v1/projects/{pid}/scans/{scan}/export")
    assert exp.status_code == 409 and exp.json()["code"] == "no_report"


def test_findings_and_evidence_cursors_do_not_cross_scans_or_accounts(env):  # noqa: F811
    eng, _, login = env
    a, ha = login("a")
    b, _ = login("b")
    pid = a.post("/v1/projects", json={"name": "p"}, headers=ha).json()["id"]
    aid = a.post(f"/v1/projects/{pid}/assets", json={"identifier": "repo"}, headers=ha).json()["id"]
    scan = _run(eng, pid, aid, 3)
    cur = a.get(f"/v1/projects/{pid}/scans/{scan}/findings?limit=1").json()["next_cursor"]
    assert a.get(f"/v1/projects/{pid}/scans/{scan}/evidence?cursor={cur}").status_code == 400
    assert b.get(f"/v1/projects/{pid}/scans/{scan}/findings?cursor={cur}").status_code == 404  # no enumeration
    assert b.get(f"/v1/projects/{pid}/scans/{scan}/evidence").status_code == 404
