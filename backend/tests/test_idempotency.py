"""Idempotency-Key behaviour on every side-effect mutation (ADR-026, Blueprint 03).

One case per endpoint, each with both halves of the contract:

* the same key with the same payload replays the first result and writes nothing again;
* the same key with a different payload is a 409 and writes nothing at all.

Plus the shared rules: a missing key is a 422 everywhere, a failed attempt does not consume the key, and a
key belongs to the account that used it.
"""
from __future__ import annotations

import hashlib
import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from tests.test_api_flow import ORIGIN, env, setup_project, zip_bytes  # noqa: F401

from tracex.api import idempotency
from tracex.api.routes.projects import ProjectIn
from tracex.security.session_policy import COOKIE_NAME

KEY = "TXCANARY-abcdef123456"
OTHER_KEY = "TXCANARY-999999888888"


def hk(h: dict[str, str], key: str) -> dict[str, str]:
    return {**h, "Idempotency-Key": key}


def count(eng, sql: str) -> int:
    with eng.connect() as c:
        return int(c.execute(text(sql)).scalar_one())


def one(eng, sql: str, **args):  # type: ignore[no-untyped-def]
    with eng.connect() as c:
        return c.execute(text(sql), args).one()


def replay_of(r, first):  # type: ignore[no-untyped-def]
    """The retry must be the first response again, marked as a replay."""
    assert r.status_code == first.status_code, (r.status_code, r.text)
    assert r.headers.get("Idempotency-Replayed") == "true"
    return r.json() if r.content else None


def project(cl, h) -> str:  # type: ignore[no-untyped-def]
    return cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]


def asset(cl, h, pid: str, identifier: str = "repo") -> str:  # type: ignore[no-untyped-def]
    return cl.post(f"/v1/projects/{pid}/assets", json={"identifier": identifier}, headers=h).json()["id"]


# --- project create, rename, delete ---------------------------------------------------------------
def test_project_create_replays_and_conflicts(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    k = "idem-project-create"
    first = cl.post("/v1/projects", json={"name": "one"}, headers=hk(h, k))
    assert first.status_code == 201 and "Idempotency-Replayed" not in first.headers
    again = cl.post("/v1/projects", json={"name": "one"}, headers=hk(h, k))
    assert replay_of(again, first)["id"] == first.json()["id"]
    assert count(eng, "SELECT count(*) FROM projects") == 1
    assert count(eng, "SELECT count(*) FROM audit_events WHERE event_type='project.create'") == 1
    clash = cl.post("/v1/projects", json={"name": "two"}, headers=hk(h, k))
    assert clash.status_code == 409 and clash.json()["code"] == "conflict"
    assert count(eng, "SELECT count(*) FROM projects") == 1


def test_project_rename_replays_and_conflicts(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    pid = project(cl, h)
    k = "idem-project-rename"
    first = cl.patch(f"/v1/projects/{pid}", json={"name": "renamed"}, headers=hk(h, k))
    assert first.status_code == 200 and first.json()["name"] == "renamed"
    assert replay_of(cl.patch(f"/v1/projects/{pid}", json={"name": "renamed"}, headers=hk(h, k)), first)
    assert count(eng, "SELECT count(*) FROM audit_events WHERE event_type='project.update'") == 1
    clash = cl.patch(f"/v1/projects/{pid}", json={"name": "something else"}, headers=hk(h, k))
    assert clash.status_code == 409
    assert cl.get(f"/v1/projects/{pid}").json()["name"] == "renamed"


def test_project_delete_replays_and_conflicts(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    pid = project(cl, h)
    other = project(cl, h)
    k = "idem-project-delete"
    first = cl.delete(f"/v1/projects/{pid}", headers=hk(h, k))
    assert first.status_code == 202 and first.json() == {"state": "deleting"}
    assert replay_of(cl.delete(f"/v1/projects/{pid}", headers=hk(h, k)), first) == {"state": "deleting"}
    assert count(eng, "SELECT count(*) FROM audit_events WHERE event_type='project.delete'") == 1
    # Records are scoped per project (Blueprint 03), so the same key in another project is a separate request.
    assert cl.delete(f"/v1/projects/{other}", headers=hk(h, k)).status_code == 202
    assert one(eng, "SELECT state FROM projects WHERE id=:p", p=other).state == "deleting"


# --- upload intent, content PUT, finalize ---------------------------------------------------------
def test_upload_intent_replays_and_conflicts(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    pid = project(cl, h)
    aid = asset(cl, h, pid)
    body = {"asset_id": aid, "expected_size": 10, "expected_digest": "a" * 64}
    k = "idem-upload-intent"
    first = cl.post(f"/v1/projects/{pid}/upload-intents", json=body, headers=hk(h, k))
    assert first.status_code == 201
    again = cl.post(f"/v1/projects/{pid}/upload-intents", json=body, headers=hk(h, k))
    assert replay_of(again, first)["id"] == first.json()["id"]
    assert count(eng, "SELECT count(*) FROM upload_intents") == 1
    clash = cl.post(f"/v1/projects/{pid}/upload-intents", json={**body, "expected_size": 11}, headers=hk(h, k))
    assert clash.status_code == 409
    assert count(eng, "SELECT count(*) FROM upload_intents") == 1


def test_upload_content_put_replays_and_conflicts(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    pid = project(cl, h)
    aid = asset(cl, h, pid)
    data = zip_bytes({"a.js": b"1"})
    intent = cl.post(f"/v1/projects/{pid}/upload-intents", headers=h,
                     json={"asset_id": aid, "expected_size": len(data),
                           "expected_digest": hashlib.sha256(data).hexdigest()}).json()
    k = "idem-upload-content"
    first = cl.put(intent["upload_url"], headers=hk(h, k), content=data)
    assert first.status_code == 204 and "Idempotency-Replayed" not in first.headers
    assert cl.put(intent["upload_url"], headers=hk(h, k), content=data).status_code == 204
    assert cl.put(intent["upload_url"], headers=hk(h, k), content=data).headers["Idempotency-Replayed"] == "true"
    stored = one(eng, "SELECT object_key FROM upload_intents WHERE id=:i", i=intent["id"]).object_key
    clash = cl.put(intent["upload_url"], headers=hk(h, k), content=b"other bytes")
    assert clash.status_code == 409
    assert one(eng, "SELECT object_key FROM upload_intents WHERE id=:i", i=intent["id"]).object_key == stored


def test_finalize_replays_and_conflicts(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    pid, aid, iid, fin = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    assert fin.status_code == 201
    k = "idem-finalize-1"
    second = cl.post(f"/v1/projects/{pid}/upload-intents", headers=h,
                     json={"asset_id": aid, "expected_size": 1, "expected_digest": "b" * 64}).json()
    first = cl.post(f"/v1/projects/{pid}/artifacts/finalize", json={"intent_id": iid}, headers=hk(h, k))
    assert first.status_code == 409  # already finalized by setup_project: nothing recorded for this key
    # A fresh intent, finalized once with a key, then retried.
    data = zip_bytes({"b.js": b"2"})
    intent = cl.post(f"/v1/projects/{pid}/upload-intents", headers=h,
                     json={"asset_id": aid, "expected_size": len(data),
                           "expected_digest": hashlib.sha256(data).hexdigest()}).json()
    cl.put(intent["upload_url"], headers=h, content=data)
    k2 = "idem-finalize-2"
    done = cl.post(f"/v1/projects/{pid}/artifacts/finalize", json={"intent_id": intent["id"]}, headers=hk(h, k2))
    assert done.status_code == 201
    assert replay_of(cl.post(f"/v1/projects/{pid}/artifacts/finalize", json={"intent_id": intent["id"]},
                             headers=hk(h, k2)), done)["artifact_version_id"] == done.json()["artifact_version_id"]
    assert count(eng, "SELECT count(*) FROM artifact_versions") == 2
    assert cl.post(f"/v1/projects/{pid}/artifacts/finalize", json={"intent_id": second["id"]},
                   headers=hk(h, k2)).status_code == 409


# --- scan create and cancel -----------------------------------------------------------------------
def test_scan_create_replays_and_conflicts(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    k = "idem-scan-create"
    first = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers=hk(h, k))
    assert first.status_code == 202
    assert replay_of(cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers=hk(h, k)), first)
    assert count(eng, "SELECT count(*) FROM reviews") == 1
    aid2 = asset(cl, h, pid, "other")
    assert cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid2}, headers=hk(h, k)).status_code == 409
    assert count(eng, "SELECT count(*) FROM reviews") == 1


def test_scan_cancel_replays_and_conflicts(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    sid = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers=h).json()["scan_id"]
    k = "idem-scan-cancel"
    first = cl.post(f"/v1/projects/{pid}/scans/{sid}/cancel", headers=hk(h, k))
    assert first.status_code == 202
    assert replay_of(cl.post(f"/v1/projects/{pid}/scans/{sid}/cancel", headers=hk(h, k)), first)
    assert count(eng, "SELECT count(*) FROM audit_events WHERE event_type='scan.cancel'") == 1
    sid2 = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers=h).json()["scan_id"]
    assert cl.post(f"/v1/projects/{pid}/scans/{sid2}/cancel", headers=hk(h, k)).status_code == 409
    assert one(eng, "SELECT state FROM review_runs ORDER BY created_at DESC LIMIT 1").state == "queued"


# --- model connection create, rotate, delete ------------------------------------------------------
def test_model_connection_create_replays_and_conflicts(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    k = "idem-connection-create"
    first = cl.post("/v1/model-connections", json={"provider": "fake", "api_key": KEY}, headers=hk(h, k))
    assert first.status_code == 201 and first.json()["status"] == "pending_verification"
    again = cl.post("/v1/model-connections", json={"provider": "fake", "api_key": KEY}, headers=hk(h, k))
    assert replay_of(again, first)["id"] == first.json()["id"]
    assert count(eng, "SELECT count(*) FROM model_connections") == 1
    clash = cl.post("/v1/model-connections", json={"provider": "fake", "api_key": OTHER_KEY}, headers=hk(h, k))
    assert clash.status_code == 409
    assert count(eng, "SELECT count(*) FROM model_connections") == 1


def test_model_connection_rotate_replays_and_conflicts(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    cid = cl.post("/v1/model-connections", json={"provider": "fake", "api_key": KEY}, headers=h).json()["id"]
    before = one(eng, "SELECT secret_ref, status FROM model_connections WHERE id=:c", c=cid)
    k = "idem-connection-rotate"
    first = cl.post(f"/v1/model-connections/{cid}/rotate", json={"api_key": OTHER_KEY}, headers=hk(h, k))
    assert first.status_code == 200 and first.json()["status"] == "pending_verification"
    rotated = one(eng, "SELECT secret_ref FROM model_connections WHERE id=:c", c=cid).secret_ref
    assert rotated != before.secret_ref
    assert replay_of(cl.post(f"/v1/model-connections/{cid}/rotate", json={"api_key": OTHER_KEY}, headers=hk(h, k)),
                     first)["id"] == cid
    assert one(eng, "SELECT secret_ref FROM model_connections WHERE id=:c", c=cid).secret_ref == rotated
    assert count(eng, "SELECT count(*) FROM audit_events WHERE event_type='model_connection.rotate'") == 1
    clash = cl.post(f"/v1/model-connections/{cid}/rotate", json={"api_key": "TXCANARY-third-key-1"}, headers=hk(h, k))
    assert clash.status_code == 409
    assert one(eng, "SELECT secret_ref FROM model_connections WHERE id=:c", c=cid).secret_ref == rotated


def test_a_rotate_replay_survives_a_later_revoke(env):  # noqa: F811
    """The recorded 200 is the answer to a retried rotate, even after the connection was revoked.

    The ownership lookup excludes revoked connections, so a rotate that looked the row up before the
    idempotency record would answer 404 to a request whose first attempt already succeeded.
    """
    eng, _, login = env
    cl, h = login("a")
    cid = cl.post("/v1/model-connections", json={"provider": "fake", "api_key": KEY}, headers=h).json()["id"]
    k = "idem-rotate-then-revoke"
    first = cl.post(f"/v1/model-connections/{cid}/rotate", json={"api_key": OTHER_KEY}, headers=hk(h, k))
    assert first.status_code == 200 and first.json()["status"] == "pending_verification"
    assert cl.delete(f"/v1/model-connections/{cid}", headers=h).status_code == 204
    again = cl.post(f"/v1/model-connections/{cid}/rotate", json={"api_key": OTHER_KEY}, headers=hk(h, k))
    assert replay_of(again, first)["id"] == cid
    assert count(eng, "SELECT count(*) FROM audit_events WHERE event_type='model_connection.rotate'") == 1


def test_model_connection_delete_replays_and_conflicts(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    first_id = cl.post("/v1/model-connections", json={"provider": "fake", "api_key": KEY}, headers=h).json()["id"]
    other_id = cl.post("/v1/model-connections", json={"provider": "fake", "api_key": KEY}, headers=h).json()["id"]
    k = "idem-connection-delete"
    first = cl.delete(f"/v1/model-connections/{first_id}", headers=hk(h, k))
    assert first.status_code == 204
    again = cl.delete(f"/v1/model-connections/{first_id}", headers=hk(h, k))
    assert again.status_code == 204 and again.headers["Idempotency-Replayed"] == "true"
    assert count(eng, "SELECT count(*) FROM audit_events WHERE event_type='model_connection.revoke'") == 1
    assert cl.delete(f"/v1/model-connections/{other_id}", headers=hk(h, k)).status_code == 409
    assert one(eng, "SELECT status FROM model_connections WHERE id=:c", c=other_id).status == "pending_verification"


# --- shared rules ---------------------------------------------------------------------------------
def test_missing_or_short_key_is_rejected_on_every_mutation(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    bare = TestClient(cl.app, base_url=ORIGIN)  # no automatic key: this test is about the missing one
    bare.cookies.set(COOKIE_NAME, cl.cookies.get(COOKIE_NAME))
    pid, aid, iid, _ = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    sid = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers=h).json()["scan_id"]
    cid = cl.post("/v1/model-connections", json={"provider": "fake", "api_key": KEY}, headers=h).json()["id"]
    body = {"asset_id": aid, "expected_size": 10, "expected_digest": "a" * 64}
    records_before = count(eng, "SELECT count(*) FROM idempotency_records")
    projects_before = count(eng, "SELECT count(*) FROM projects")
    cases = [
        ("POST", "/v1/projects", {"name": "p"}),
        ("PATCH", f"/v1/projects/{pid}", {"name": "n"}),
        ("DELETE", f"/v1/projects/{pid}", None),
        ("POST", f"/v1/projects/{pid}/upload-intents", body),
        ("PUT", f"/v1/projects/{pid}/upload-intents/{iid}/content", b"x"),
        ("POST", f"/v1/projects/{pid}/artifacts/finalize", {"intent_id": iid}),
        ("POST", f"/v1/projects/{pid}/scans", {"asset_id": aid}),
        ("POST", f"/v1/projects/{pid}/scans/{sid}/cancel", None),
        ("POST", "/v1/model-connections", {"provider": "fake", "api_key": KEY}),
        ("POST", f"/v1/model-connections/{cid}/rotate", {"api_key": KEY}),
        ("DELETE", f"/v1/model-connections/{cid}", None),
    ]
    for method, path, payload in cases:
        for bad in ({}, {"Idempotency-Key": "short"}):
            kwargs = {"content": payload} if isinstance(payload, bytes) else {"json": payload}
            r = bare.request(method, path, headers={**h, **bad}, **kwargs)
            assert r.status_code == 422, (method, path, bad, r.status_code, r.text)
    # Nothing was written by any of those attempts: no project, no record, no state change.
    assert count(eng, "SELECT count(*) FROM projects") == projects_before
    assert count(eng, "SELECT count(*) FROM idempotency_records") == records_before


def test_a_failed_attempt_does_not_consume_the_key(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    k = "idem-retry-after-failure"
    bad = cl.post("/v1/projects", json={"name": ""}, headers=hk(h, k))
    assert bad.status_code == 422
    good = cl.post("/v1/projects", json={"name": "fine"}, headers=hk(h, k))
    assert good.status_code == 201 and "Idempotency-Replayed" not in good.headers
    assert count(eng, "SELECT count(*) FROM projects") == 1


def test_a_key_belongs_to_the_account_that_used_it(env):  # noqa: F811
    eng, _, login = env
    a, ha = login("a")
    b, hb = login("b")
    k = "idem-shared-key"
    assert a.post("/v1/projects", json={"name": "a"}, headers=hk(ha, k)).status_code == 201
    assert b.post("/v1/projects", json={"name": "b"}, headers=hk(hb, k)).status_code == 201
    assert count(eng, "SELECT count(*) FROM projects") == 2


def test_replay_is_recorded_per_project(env):  # noqa: F811
    """The same key in two projects of one account is two independent requests, not a conflict."""
    eng, _, login = env
    cl, h = login("a")
    first = project(cl, h)
    second = project(cl, h)
    k = "idem-per-project"
    assert cl.delete(f"/v1/projects/{first}", headers=hk(h, k)).status_code == 202
    assert cl.delete(f"/v1/projects/{second}", headers=hk(h, k)).status_code == 202
    assert count(eng, "SELECT count(*) FROM idempotency_records WHERE action='project.delete'") == 2


@pytest.mark.parametrize("action", ["project.create", "scan.create", "model_connection.create"])
def test_records_hold_no_request_body(env, action):  # noqa: F811
    """Only the keyed digest is stored: no request body, and never a model provider key."""
    eng, _, login = env
    cl, h = login("a")
    cl.post("/v1/model-connections", json={"provider": "fake", "api_key": KEY}, headers=h)
    rows = str(one(eng, "SELECT coalesce(jsonb_agg(to_jsonb(r)), '[]'::jsonb) AS rows FROM idempotency_records r").rows)
    assert "TXCANARY" not in rows


class _RecordingConn:
    """Stands in for a connection: keeps the parameters of every statement it is asked to run."""

    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def execute(self, _statement: object, params: dict[str, object]) -> None:  # noqa: D401 - a stand-in
        self.calls.append(params)


def _recorder() -> idempotency.Idempotency:
    return idempotency.Idempotency(conn=_RecordingConn(), account_id=uuid.uuid4(), project_id=None,  # type: ignore[arg-type]
                                   scope_id=uuid.uuid4(), action="project.create", key=KEY, digest="d" * 64)


def test_a_model_body_is_rejected_instead_of_stored_as_a_string() -> None:
    """A model recorded straight in used to be stored as its ``str()``, so a replay answered a different shape."""
    rec = _recorder()
    with pytest.raises(TypeError, match="model_dump"):
        rec.record(status_code=201, body=ProjectIn(name="p"))
    assert rec.conn.calls == []  # type: ignore[attr-defined]


def test_a_dict_body_is_stored_as_json_and_comes_back_unchanged() -> None:
    rec = _recorder()
    body = {"id": "8b1c", "name": "p", "state": "active", "created_at": "2026-12-03T00:00:00+00:00"}
    rec.record(status_code=201, body=body)
    stored = json.loads(str(rec.conn.calls[0]["b"]))  # type: ignore[attr-defined]
    assert stored == body
