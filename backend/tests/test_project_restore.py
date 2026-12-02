"""Project restore window (ADR-019): delete, restore inside 48 hours, refuse after, purge still removes everything."""
from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from alembic import command
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from tests.conftest import alembic_config
from tests.helpers import KeyedClient
from tests.test_foundation_units import NOW
from tests.test_project_purge import count_rows, fill_run, project_with_upload

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.infrastructure.storage.objects import LocalObjectStore
from tracex.modules.identity import sessions
from tracex.modules.projects.purge import PROJECT_TABLES_IN_PURGE_ORDER, purge_due_projects, purge_project
from tracex.security.session_policy import COOKIE_NAME, csrf_for, hash_token

ORIGIN = "https://localhost"
SECRET = "r" * 40
GRACE = load_limits().project_purge_grace_seconds
HOUR = timedelta(hours=1)


@pytest.fixture()
def env(fresh_db_url, tmp_path):
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    store = LocalObjectStore(tmp_path / "obj")
    clock = [NOW]
    app = create_app(eng, Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                                   secret_store_dir=tmp_path / "sec", object_store_dir=tmp_path / "obj"),
                     load_limits(), clock=lambda: clock[0], store=store)

    def login(subject: str):
        with eng.begin() as c:
            acc = c.execute(text("INSERT INTO accounts(email) VALUES (:s || '@x.test') RETURNING id"),
                            {"s": subject}).scalar_one()
            token = sessions.create_session(c, acc, NOW, 30 * 86400)  # outlives the window the tests walk through
        client = KeyedClient(app, base_url=ORIGIN)
        client.cookies.set(COOKIE_NAME, token)
        return client, {"Origin": ORIGIN, "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(token))}

    yield eng, store, login, clock
    eng.dispose()


def test_the_window_is_48_hours() -> None:
    assert GRACE == 48 * 3600


def test_delete_then_restore_inside_the_window_returns_the_project_and_its_artifacts(env) -> None:
    eng, store, login, clock = env
    client, headers = login("a")
    pid, scan_id = project_with_upload(client, headers, "second chance")
    fill_run(eng, pid, scan_id)
    artifacts_before = client.get(f"/v1/projects/{pid}/artifacts").json()["items"]
    assert len(artifacts_before) == 1
    keys_before = store.list_keys(f"projects/{pid}")
    assert keys_before

    assert client.delete(f"/v1/projects/{pid}", headers=headers).status_code == 202
    assert client.get(f"/v1/projects/{pid}").status_code == 404

    clock[0] = NOW + 47 * HOUR + timedelta(minutes=59)
    r = client.post(f"/v1/projects/{pid}/restore", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["id"] == pid and r.json()["state"] == "active" and r.json()["name"] == "second chance"

    # Everything that was stored is back and readable.
    assert client.get(f"/v1/projects/{pid}").status_code == 200
    assert [i["id"] for i in client.get("/v1/projects").json()["items"]] == [pid]
    assert client.get(f"/v1/projects/{pid}/artifacts").json()["items"] == artifacts_before
    assert client.get(f"/v1/projects/{pid}/scans/{scan_id}/report").status_code == 200
    assert store.list_keys(f"projects/{pid}") == keys_before
    with eng.connect() as c:
        events = [r.event_type for r in c.execute(text(
            "SELECT event_type FROM audit_events WHERE project_id=:p ORDER BY occurred_at, id"), {"p": pid})]
    assert "project.delete" in events and events[-1] == "project.restore"

    # The restore is a fresh start: the purge does not touch it, now or at the time the delete would have expired.
    later = NOW + timedelta(seconds=GRACE + 1)
    assert purge_project(eng, store, uuid.UUID(pid), later, grace_seconds=GRACE) is None
    assert purge_due_projects(eng, store, load_limits(), later) == []
    assert count_rows(eng, "artifact_versions", pid) == 1
    assert client.get(f"/v1/projects/{pid}").status_code == 200

    # A deleted project can be deleted again and gets a new window counted from that second delete.
    assert client.delete(f"/v1/projects/{pid}", headers=headers).status_code == 202
    assert client.post(f"/v1/projects/{pid}/restore", headers=headers).status_code == 200


def test_restore_does_not_revive_work_the_delete_cancelled(env) -> None:
    eng, _, login, clock = env
    client, headers = login("a")
    pid, _ = project_with_upload(client, headers, "busy")
    assert client.delete(f"/v1/projects/{pid}", headers=headers).status_code == 202
    assert client.post(f"/v1/projects/{pid}/restore", headers=headers).status_code == 200
    with eng.connect() as c:
        assert c.execute(text("SELECT state FROM jobs WHERE project_id=:p"), {"p": pid}).scalar_one() == "cancelled"
        assert c.execute(text("SELECT state FROM review_runs WHERE project_id=:p"), {"p": pid}).scalar_one() == "cancelled"


def test_delete_wait_past_the_window_then_restore_is_refused_and_purge_still_removes_everything(env) -> None:
    eng, store, login, clock = env
    client, headers = login("a")
    pid, scan_id = project_with_upload(client, headers, "too late")
    fill_run(eng, pid, scan_id)
    assert client.delete(f"/v1/projects/{pid}", headers=headers).status_code == 202

    clock[0] = NOW + 48 * HOUR + timedelta(seconds=1)
    r = client.post(f"/v1/projects/{pid}/restore", headers=headers)
    assert r.status_code == 410
    assert r.json()["code"] == "restore_window_closed"
    assert set(r.json()) == {"code", "message", "request_id", "retryable"}
    # Refused cleanly: still deleting, nothing changed, no access.
    with eng.connect() as c:
        assert c.execute(text("SELECT state FROM projects WHERE id=:p"), {"p": pid}).scalar_one() == "deleting"
        assert c.execute(text("SELECT count(*) FROM audit_events WHERE event_type='project.restore'")).scalar_one() == 0
    assert client.get(f"/v1/projects/{pid}").status_code == 404
    assert count_rows(eng, "artifact_versions", pid) == 1

    # Purge removes everything afterwards.
    report = purge_project(eng, store, uuid.UUID(pid), clock[0], grace_seconds=GRACE)
    assert report is not None and report.rows_removed > 0
    for table in PROJECT_TABLES_IN_PURGE_ORDER:
        assert count_rows(eng, table, pid) == 0, table
    assert store.list_keys(f"projects/{pid}") == []
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM projects WHERE id=:p"), {"p": pid}).scalar_one() == 0
    # A purged project is gone: the same 404 as any project that does not exist.
    gone = client.post(f"/v1/projects/{pid}/restore", headers=headers)
    assert gone.status_code == 404 and gone.json()["code"] == "not_found"


def test_the_window_closes_at_the_exact_instant_the_purge_opens(env) -> None:
    eng, store, login, clock = env
    client, headers = login("a")
    pid, _ = project_with_upload(client, headers, "boundary")
    assert client.delete(f"/v1/projects/{pid}", headers=headers).status_code == 202
    just_before = NOW + timedelta(seconds=GRACE) - timedelta(microseconds=1)
    assert purge_project(eng, store, uuid.UUID(pid), just_before, grace_seconds=GRACE) is None  # purge not yet allowed
    clock[0] = just_before
    assert client.post(f"/v1/projects/{pid}/restore", headers=headers).status_code == 200  # restore still allowed
    assert client.delete(f"/v1/projects/{pid}", headers=headers).status_code == 202  # new window from just_before
    clock[0] = just_before + timedelta(seconds=GRACE)
    assert client.post(f"/v1/projects/{pid}/restore", headers=headers).status_code == 410  # restore closed ...
    assert purge_project(eng, store, uuid.UUID(pid), clock[0], grace_seconds=GRACE) is not None  # ... purge open


def test_restore_is_the_owners_only_and_only_for_deleted_projects(env) -> None:
    eng, _, login, clock = env
    a, ha = login("a")
    b, hb = login("b")
    pid, _ = project_with_upload(a, ha, "mine")
    # An active project is not restorable.
    assert a.post(f"/v1/projects/{pid}/restore", headers=ha).status_code == 404
    assert a.delete(f"/v1/projects/{pid}", headers=ha).status_code == 202
    # Another account gets the same 404 as for an id that never existed.
    foreign = b.post(f"/v1/projects/{pid}/restore", headers=hb)
    missing = b.post(f"/v1/projects/{uuid.uuid4()}/restore", headers=hb)
    malformed = b.post("/v1/projects/not-a-uuid/restore", headers=hb)
    assert (foreign.status_code, missing.status_code, malformed.status_code) == (404, 404, 404)
    assert foreign.json()["code"] == missing.json()["code"] == "not_found"
    with eng.connect() as c:
        assert c.execute(text("SELECT state FROM projects WHERE id=:p"), {"p": pid}).scalar_one() == "deleting"
    # Without a session, or without the CSRF token, nothing happens either.
    assert KeyedClient(a.app, base_url=ORIGIN).post(f"/v1/projects/{pid}/restore", headers={"Origin": ORIGIN}).status_code == 401
    assert a.post(f"/v1/projects/{pid}/restore", headers={"Origin": ORIGIN}).status_code == 403
    assert a.post(f"/v1/projects/{pid}/restore", headers=ha).status_code == 200


def test_restore_retry_with_the_same_key_replays(env) -> None:
    _, _, login, _ = env
    client, headers = login("a")
    pid, _ = project_with_upload(client, headers, "retry")
    client.delete(f"/v1/projects/{pid}", headers=headers)
    key = {"Idempotency-Key": "restore-retry-0001"}
    first = client.post(f"/v1/projects/{pid}/restore", headers={**headers, **key})
    again = client.post(f"/v1/projects/{pid}/restore", headers={**headers, **key})
    assert first.status_code == again.status_code == 200
    assert again.headers["Idempotency-Replayed"] == "true" and again.json() == first.json()


def test_restore_route_has_a_matrix_row() -> None:
    from tracex.security.authz_matrix import declared

    row = declared()[("POST", "/v1/projects/{project_id}/restore")]
    assert row.csrf_required and row.scope == "project" and "restore window" in row.ownership  # type: ignore[operator]
