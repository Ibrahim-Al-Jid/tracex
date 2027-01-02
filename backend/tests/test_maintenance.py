"""The scheduled maintenance pass (R1.1 A2, A3, A4; ADR-034).

What is pinned here: an abandoned upload loses its bytes and keeps its row, a finalized upload and an upload inside
its window are never touched, bytes an artifact still names survive, Idempotency-Key records past their retention are
deleted, a project whose restore window closed is purged by the pass, and a second pass finds nothing to do.
"""
from __future__ import annotations

import hashlib
import io
import zipfile
from datetime import timedelta

import pytest
from alembic import command
from pydantic import SecretStr
from sqlalchemy import create_engine, event, text
from tests.conftest import alembic_config
from tests.helpers import KeyedClient
from tests.test_foundation_units import NOW

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.infrastructure.storage.objects import LocalObjectStore, ObjectUnavailable
from tracex.modules.identity import sessions
from tracex.modules.ingestion.service import stored_ref
from tracex.modules.maintenance import service as maintenance_service
from tracex.modules.maintenance.service import expire_idempotency_records, expire_upload_intents, run_pass
from tracex.security.session_policy import COOKIE_NAME, csrf_for, hash_token

ORIGIN = "https://localhost"
SECRET = "m" * 40
GRACE = load_limits().project_purge_grace_seconds


def zip_bytes(files: dict[str, bytes]) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for name, body in files.items():
            # A fixed entry timestamp. writestr stamps the current time, so two calls a second apart
            # returned different bytes and any test that built an intent from one call and uploaded
            # another call's bytes failed on the digest.
            z.writestr(zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0)), body)
    return b.getvalue()


@pytest.fixture()
def env(fresh_db_url, tmp_path):
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    store = LocalObjectStore(tmp_path / "obj")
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

    yield eng, store, login
    eng.dispose()


def project(client: KeyedClient, headers: dict[str, str], name: str) -> tuple[str, str]:
    pid = client.post("/v1/projects", json={"name": name}, headers=headers).json()["id"]
    aid = client.post(f"/v1/projects/{pid}/assets", json={"identifier": "repo"}, headers=headers).json()["id"]
    return pid, aid


def upload(client: KeyedClient, headers: dict[str, str], pid: str, aid: str, data: bytes) -> str:
    """An intent with its bytes stored, and no finalize: the shape an abandoned upload leaves behind."""
    intent = client.post(f"/v1/projects/{pid}/upload-intents", headers=headers,
                         json={"asset_id": aid, "expected_size": len(data),
                               "expected_digest": hashlib.sha256(data).hexdigest()}).json()
    assert client.put(intent["upload_url"], headers=headers, content=data).status_code == 204
    return str(intent["id"])


def expire_now(eng, intent_id: str, when) -> None:
    with eng.begin() as c:
        c.execute(text("UPDATE upload_intents SET expires_at=:e WHERE id=:i"), {"e": when, "i": intent_id})


def intent_state(eng, intent_id: str) -> str:
    with eng.connect() as c:
        return str(c.execute(text("SELECT state FROM upload_intents WHERE id=:i"), {"i": intent_id}).scalar_one())


def test_an_abandoned_intent_loses_its_bytes_and_keeps_its_row(env) -> None:
    eng, store, login = env
    client, headers = login("a")
    pid, aid = project(client, headers, "abandoned")
    intent_id = upload(client, headers, pid, aid, zip_bytes({"a.js": b"x=1"}))
    assert store.list_keys(f"projects/{pid}")

    expire_now(eng, intent_id, NOW - timedelta(seconds=1))
    report = run_pass(eng, store, load_limits(), NOW)

    assert report.intents_expired == 1
    assert report.intent_objects == 1
    assert store.list_keys(f"projects/{pid}") == []
    # The row stays: it is the record of what was attempted, and the project purge is what removes it.
    assert intent_state(eng, intent_id) == "expired"


def test_a_finalized_upload_is_never_swept(env) -> None:
    eng, store, login = env
    client, headers = login("a")
    pid, aid = project(client, headers, "finalized")
    data = zip_bytes({"a.js": b"x=1"})
    intent_id = upload(client, headers, pid, aid, data)
    assert client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers,
                       json={"intent_id": intent_id}).status_code == 201

    # Even with an expiry in the past, a finalized intent's bytes belong to an artifact version.
    expire_now(eng, intent_id, NOW - timedelta(seconds=1))
    report = run_pass(eng, store, load_limits(), NOW)

    assert report.intents_expired == 0
    assert store.list_keys(f"projects/{pid}")
    assert intent_state(eng, intent_id) == "finalized"


def test_an_intent_inside_its_window_is_untouched(env) -> None:
    eng, store, login = env
    client, headers = login("a")
    pid, aid = project(client, headers, "recent")
    intent_id = upload(client, headers, pid, aid, zip_bytes({"a.js": b"x=1"}))

    report = run_pass(eng, store, load_limits(), NOW)

    assert report.intents_expired == 0
    assert store.list_keys(f"projects/{pid}")
    assert intent_state(eng, intent_id) == "pending"


def test_bytes_an_artifact_still_names_are_kept(env) -> None:
    """Identical bytes are stored once per project and reused (ADR-028), so a pending intent may point at them."""
    eng, store, login = env
    client, headers = login("a")
    pid, aid = project(client, headers, "reused")
    data = zip_bytes({"a.js": b"x=1"})
    intent_id = upload(client, headers, pid, aid, data)
    with eng.begin() as c:
        row = c.execute(text("SELECT object_key, object_version FROM upload_intents WHERE id=:i"),
                        {"i": intent_id}).one()
        ref = stored_ref(str(row.object_key), row.object_version)
        key, version = ref.key, ref.version
        artifact = c.execute(
            text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,'zip','earlier') RETURNING id"),
            {"p": pid, "a": aid}).scalar_one()
        c.execute(
            text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes,provenance) "
                 "VALUES (:p,:ar,:k,:v,:d,:s,'{}')"),
            {"p": pid, "ar": artifact, "k": key, "v": version, "d": hashlib.sha256(data).hexdigest(), "s": len(data)})
    expire_now(eng, intent_id, NOW - timedelta(seconds=1))

    report = run_pass(eng, store, load_limits(), NOW)

    assert report.intents_expired == 1
    assert report.intent_objects == 0
    assert store.list_keys(f"projects/{pid}")


def test_idempotency_records_past_their_retention_are_deleted(env) -> None:
    eng, store, login = env
    client, headers = login("a")
    project(client, headers, "keys")
    with eng.begin() as c:
        account = c.execute(text("SELECT id FROM accounts LIMIT 1")).scalar_one()
        for key, age in (("old-key-0001", timedelta(days=8)), ("new-key-0001", timedelta(days=1))):
            c.execute(
                text("INSERT INTO idempotency_records(account_id,project_id,scope_id,action,idempotency_key,"
                     "request_digest,status_code,response_body,created_at) "
                     "VALUES (:a,NULL,gen_random_uuid(),'project.create',:k,:d,201,'{}'::jsonb,:t)"),
                {"a": account, "k": key, "d": "b" * 64, "t": NOW - age})

    report = run_pass(eng, store, load_limits(), NOW)

    assert report.idempotency_records == 1
    with eng.connect() as c:
        left = c.execute(text("SELECT idempotency_key FROM idempotency_records")).scalars().all()
    # The project creation above left a record of its own, made at NOW, which is inside the window.
    assert "new-key-0001" in left and "old-key-0001" not in left


def test_the_pass_purges_a_project_whose_restore_window_closed(env) -> None:
    eng, store, login = env
    client, headers = login("a")
    pid, aid = project(client, headers, "doomed")
    data = zip_bytes({"a.js": b"x=1"})
    intent_id = upload(client, headers, pid, aid, data)
    assert client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers,
                       json={"intent_id": intent_id}).status_code == 201
    assert client.delete(f"/v1/projects/{pid}", headers=headers).status_code == 202
    assert store.list_keys(f"projects/{pid}")

    report = run_pass(eng, store, load_limits(), NOW + timedelta(seconds=GRACE + 1))

    assert report.projects == 1
    assert report.rows > 0 and report.objects >= 1
    assert store.list_keys(f"projects/{pid}") == []
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM projects WHERE id=:p"), {"p": pid}).scalar_one() == 0


def test_a_second_pass_finds_nothing_to_do(env) -> None:
    eng, store, login = env
    client, headers = login("a")
    pid, aid = project(client, headers, "quiet")
    intent_id = upload(client, headers, pid, aid, zip_bytes({"a.js": b"x=1"}))
    expire_now(eng, intent_id, NOW - timedelta(seconds=1))
    assert run_pass(eng, store, load_limits(), NOW).intents_expired == 1

    again = run_pass(eng, store, load_limits(), NOW)

    assert again.projects == 0 and again.rows == 0 and again.objects == 0
    assert again.intents_expired == 0 and again.intent_objects == 0 and again.idempotency_records == 0


def test_the_sweeps_are_bounded_by_their_limits(env) -> None:
    eng, store, login = env
    client, headers = login("a")
    pid, aid = project(client, headers, "bounded")
    first = upload(client, headers, pid, aid, zip_bytes({"a.js": b"x=1"}))
    second = upload(client, headers, pid, aid, zip_bytes({"b.js": b"y=2"}))
    expire_now(eng, first, NOW - timedelta(minutes=2))
    expire_now(eng, second, NOW - timedelta(minutes=1))
    with eng.begin() as c:
        account = c.execute(text("SELECT id FROM accounts LIMIT 1")).scalar_one()
        for key in ("old-key-0001", "old-key-0002"):
            c.execute(
                text("INSERT INTO idempotency_records(account_id,project_id,scope_id,action,idempotency_key,"
                     "request_digest,status_code,response_body,created_at) "
                     "VALUES (:a,NULL,gen_random_uuid(),'project.create',:k,:d,201,'{}'::jsonb,:t)"),
                {"a": account, "k": key, "d": "b" * 64, "t": NOW - timedelta(days=8)})

    # One row per sweep per pass: the oldest intent goes first, and one key at a time.
    assert expire_upload_intents(eng, store, NOW, limit=1) == (1, 1)
    assert intent_state(eng, first) == "expired" and intent_state(eng, second) == "pending"
    assert expire_idempotency_records(eng, load_limits(), NOW, limit=1) == 1
    assert expire_idempotency_records(eng, load_limits(), NOW, limit=1) == 1
    assert expire_idempotency_records(eng, load_limits(), NOW, limit=1) == 0
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM projects WHERE id=:p"), {"p": pid}).scalar_one() == 1


def test_the_pass_reports_the_raw_diagnostics_it_expired(env, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """The sweep's count was thrown away, so an operator reading the pass could not tell a quiet sweep from a dead one.

    The retention window and the sweep itself are unchanged: what the pass reports now includes how many tool outputs it
    dropped, next to the cache entries and the idempotency records it already counted.
    """
    eng, store, login = env
    monkeypatch.setattr(maintenance_service, "expire_raw_diagnostics", lambda *args, **kwargs: 3)
    assert run_pass(eng, store, load_limits(), NOW).raw_diagnostics == 3


def test_a_rejected_archive_loses_its_bytes_on_the_next_pass(env) -> None:
    """A rejection is committed by the request, so the pass is what reclaims the bytes (ERR-25).

    The rejection path is the one hostile input takes: a rejected archive used to keep its bytes for the life of the
    project, with no row any sweep would ever select. The state stays ``rejected``, because it is what tells the
    person why their upload closed.
    """
    eng, store, login = env
    client, headers = login("a")
    pid, aid = project(client, headers, "rejected")
    data = zip_bytes({"../escape.js": b"x=1"})
    intent_id = upload(client, headers, pid, aid, data)
    assert store.list_keys(f"projects/{pid}")

    rejected = client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers, json={"intent_id": intent_id})
    assert rejected.status_code == 422, rejected.text
    assert intent_state(eng, intent_id) == "rejected"
    assert store.list_keys(f"projects/{pid}"), "the bytes are still there until the pass reclaims them"

    report = run_pass(eng, store, load_limits(), NOW)

    assert report.intent_objects == 1
    assert store.list_keys(f"projects/{pid}") == []
    assert intent_state(eng, intent_id) == "rejected"
    # And a second pass has nothing left to do.
    assert run_pass(eng, store, load_limits(), NOW).intent_objects == 0


def test_bytes_another_intent_reuses_are_kept_when_a_rejected_one_is_swept(env) -> None:
    """The reuse guard covers intents as well as artifact versions: a rejected intent's key may still be needed."""
    eng, store, login = env
    client, headers = login("a")
    pid, aid = project(client, headers, "reuse-guard")
    data = zip_bytes({"../escape.js": b"x=1"})
    rejected_id = upload(client, headers, pid, aid, data)
    with eng.begin() as c:
        row = c.execute(text("SELECT object_key, object_version FROM upload_intents WHERE id=:i"),
                        {"i": rejected_id}).one()
        ref = stored_ref(str(row.object_key), row.object_version)
        # A second intent that reuses those bytes instead of writing its own (ADR-028). Its own key is distinct,
        # which the unique constraint on object_key requires, and it owns no bytes of its own.
        c.execute(text("INSERT INTO upload_intents(project_id,asset_id,created_by,artifact_kind,object_key,"
                       "reuse_object_key,reuse_object_version,expected_digest,expected_size,expires_at) "
                       "SELECT project_id,asset_id,created_by,artifact_kind,"
                       # The key may carry the version packed after ".zip" or not, depending on the writer, so the
                       # suffix is replaced in either shape and the rest of the key is kept.
                       "regexp_replace(object_key, '\\.zip(@|$)', '.reuse.zip\\1'),:k,:v,expected_digest,"
                       "expected_size,:e FROM upload_intents WHERE id=:i"),
                  {"k": ref.key, "v": ref.version, "e": NOW + timedelta(days=1), "i": rejected_id})
    assert client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers,
                       json={"intent_id": rejected_id}).status_code == 422

    report = run_pass(eng, store, load_limits(), NOW)

    assert report.intent_objects == 0
    assert store.list_keys(f"projects/{pid}"), "bytes a later intent reuses are not this pass's to delete"


def test_the_state_is_committed_before_any_bytes_are_deleted(env) -> None:
    """The ordering the pass must keep: a state change that cannot be rolled back comes before a deletion (ERR-05).

    The two are recorded as they happen, so the assertion is about the order and not about the row counts: a pass
    that deleted first and committed afterwards could lose an upload whose intent still reads ``pending``.
    """
    eng, store, login = env
    client, headers = login("a")
    pid, aid = project(client, headers, "ordered")
    intent_id = upload(client, headers, pid, aid, zip_bytes({"a.js": b"x=1"}))
    expire_now(eng, intent_id, NOW - timedelta(seconds=1))
    events: list[str] = []

    class Recording:
        def __init__(self, inner) -> None:
            self.inner = inner

        def delete_all_versions(self, key: str) -> int:
            events.append("delete")
            return self.inner.delete_all_versions(key)

        def list_keys(self, prefix: str) -> list[str]:
            return self.inner.list_keys(prefix)

    event.listen(eng, "commit", lambda _conn: events.append("commit"))
    expire_upload_intents(eng, Recording(store), NOW)  # type: ignore[arg-type]

    assert events.index("commit") < events.index("delete")
    assert intent_state(eng, intent_id) == "expired"


def test_a_deletion_that_fails_leaves_the_state_committed_and_the_bytes_in_place(env) -> None:
    """A store that cannot answer must not roll back the state change, and must not lose the bytes either."""
    eng, store, login = env
    client, headers = login("a")
    pid, aid = project(client, headers, "store-down")
    intent_id = upload(client, headers, pid, aid, zip_bytes({"a.js": b"x=1"}))
    expire_now(eng, intent_id, NOW - timedelta(seconds=1))

    class Unavailable:
        def delete_all_versions(self, key: str) -> int:
            raise ObjectUnavailable("object store call failed: SlowDown")

        def list_keys(self, prefix: str) -> list[str]:
            return store.list_keys(prefix)

    expired, objects = expire_upload_intents(eng, Unavailable(), NOW)  # type: ignore[arg-type]

    assert (expired, objects) == (1, 0)
    assert intent_state(eng, intent_id) == "expired"
    assert store.list_keys(f"projects/{pid}"), "a failed deletion is retried, not compensated by losing the row"


def test_a_pass_that_could_not_delete_is_retried_by_the_next_one(env) -> None:
    """The row keeps the version it points at until its bytes are gone, so a crash between the two is recoverable."""
    eng, store, login = env
    client, headers = login("a")
    pid, aid = project(client, headers, "retry")
    intent_id = upload(client, headers, pid, aid, zip_bytes({"a.js": b"x=1"}))
    expire_now(eng, intent_id, NOW - timedelta(seconds=1))

    class Unavailable:
        def delete_all_versions(self, key: str) -> int:
            raise ObjectUnavailable("object store call failed: SlowDown")

        def list_keys(self, prefix: str) -> list[str]:
            return store.list_keys(prefix)

    assert expire_upload_intents(eng, Unavailable(), NOW)[0] == 1  # type: ignore[arg-type]
    with eng.connect() as c:
        pointer = c.execute(text("SELECT object_key, object_version FROM upload_intents WHERE id=:i"),
                            {"i": intent_id}).one()
    assert stored_ref(str(pointer.object_key), pointer.object_version).version is not None, \
        "the pointer stays, so the next pass can find the bytes it still owes"
    assert store.list_keys(f"projects/{pid}")

    assert expire_upload_intents(eng, store, NOW)[1] == 1

    assert store.list_keys(f"projects/{pid}") == []
    with eng.connect() as c:
        cleared = c.execute(text("SELECT object_key, object_version FROM upload_intents WHERE id=:i"),
                            {"i": intent_id}).one()
    assert stored_ref(str(cleared.object_key), cleared.object_version).version is None, \
        "a finished row is not looked at again"


def test_a_finished_intent_is_not_deleted_a_second_time(env) -> None:
    eng, store, login = env
    client, headers = login("a")
    pid, aid = project(client, headers, "once")
    intent_id = upload(client, headers, pid, aid, zip_bytes({"a.js": b"x=1"}))
    expire_now(eng, intent_id, NOW - timedelta(seconds=1))
    calls: list[str] = []

    class Recording:
        def delete_all_versions(self, key: str) -> int:
            calls.append(key)
            return store.delete_all_versions(key)

        def list_keys(self, prefix: str) -> list[str]:
            return store.list_keys(prefix)

    assert expire_upload_intents(eng, Recording(), NOW)[1] == 1  # type: ignore[arg-type]
    assert expire_upload_intents(eng, Recording(), NOW)[1] == 0  # type: ignore[arg-type]
    assert len(calls) == 1


def test_the_rows_four_features_leave_behind_are_swept(env) -> None:
    """IMP-45: dead sessions, spent reset tokens, old exports and old verification history all grow with use."""
    eng, store, login = env
    client, headers = login("a")
    pid, aid = project(client, headers, "sweep")
    limits = load_limits()
    long_ago = NOW - timedelta(days=limits.export_retention_days + 1)
    with eng.begin() as c:
        account = c.execute(text("SELECT id FROM accounts LIMIT 1")).scalar_one()
        # One session long dead, one still live.
        sessions.create_session(c, account, long_ago - timedelta(seconds=limits.dead_session_grace_seconds), 60)
        sessions.create_session(c, account, NOW, 3600)
        c.execute(text("INSERT INTO password_reset_tokens(account_id,token_hash,expires_at) "
                       "VALUES (:a,'spent-token',:e)"), {"a": account, "e": long_ago})
        review = c.execute(text("INSERT INTO reviews(project_id,request_digest,idempotency_key,requested_by) "
                                "VALUES (:p,'d','sweep-key-0001',:a) RETURNING id"), {"p": pid, "a": account}).scalar_one()
        run = c.execute(text("INSERT INTO review_runs(project_id,review_id) VALUES (:p,:r) RETURNING id"),
                        {"p": pid, "r": review}).scalar_one()
        report_id = c.execute(
            text("INSERT INTO reports(project_id,run_id,schema_version,projection_digest,payload_ref,report_date,ordinal) "
                 "VALUES (:p,:r,1,:d,'stored',current_date,1) RETURNING id"), {"p": pid, "r": run, "d": "0" * 64}).scalar_one()
        c.execute(text("INSERT INTO exports(project_id,report_id,format,object_ref,digest,actor_id) "
                       "VALUES (:p,:r,'pdf',:o,'d',:a)"),
                  {"p": pid, "r": report_id, "a": account,
                   "o": f"projects/{pid}/runs/report-old.pdf@{'0' * 16}-{'0' * 12}"})
        c.execute(text("UPDATE exports SET created_at=:t"), {"t": long_ago})

    report = run_pass(eng, store, limits, NOW)

    assert (report.sessions, report.reset_tokens, report.exports) == (1, 1, 1)
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM sessions WHERE expires_at < :n"), {"n": NOW}).scalar() == 0
        assert c.execute(text("SELECT count(*) FROM sessions WHERE expires_at > :n"), {"n": NOW}).scalar() >= 1
        assert c.execute(text("SELECT count(*) FROM exports")).scalar() == 0


def test_an_export_object_that_cannot_be_removed_is_logged_and_the_sweep_continues(env) -> None:
    """The export row goes in the transaction; if the store then refuses, the row is still gone and the pass goes on."""
    eng, store, login = env
    client, headers = login("a")
    pid, aid = project(client, headers, "export-store-down")
    limits = load_limits()
    long_ago = NOW - timedelta(days=limits.export_retention_days + 1)
    with eng.begin() as c:
        account = c.execute(text("SELECT id FROM accounts LIMIT 1")).scalar_one()
        review = c.execute(text("INSERT INTO reviews(project_id,request_digest,idempotency_key,requested_by) "
                                "VALUES (:p,'d','sweep-key-0002',:a) RETURNING id"), {"p": pid, "a": account}).scalar_one()
        run = c.execute(text("INSERT INTO review_runs(project_id,review_id) VALUES (:p,:r) RETURNING id"),
                        {"p": pid, "r": review}).scalar_one()
        report_id = c.execute(
            text("INSERT INTO reports(project_id,run_id,schema_version,projection_digest,payload_ref,report_date,ordinal) "
                 "VALUES (:p,:r,1,:d,'stored',current_date,1) RETURNING id"), {"p": pid, "r": run, "d": "0" * 64}).scalar_one()
        c.execute(text("INSERT INTO exports(project_id,report_id,format,object_ref,digest,actor_id) "
                       "VALUES (:p,:r,'pdf',:o,'d',:a)"),
                  {"p": pid, "r": report_id, "a": account,
                   "o": f"projects/{pid}/runs/report-gone.pdf@{'0' * 16}-{'0' * 12}"})
        c.execute(text("UPDATE exports SET created_at=:t"), {"t": long_ago})

    class Unavailable:
        def delete_version(self, _key: str, _version: str) -> None:
            raise ObjectUnavailable("object store call failed: SlowDown")

        def list_keys(self, _prefix: str) -> list[str]:
            return []

    _sessions, _resets, exports, _verifications = maintenance_service.sweep_finished_rows(
        eng, Unavailable(), limits, NOW)  # type: ignore[arg-type]

    assert exports == 1
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM exports")).scalar() == 0
