"""Upload finalize hardening (R1.1 A4): digest pinning, approved ZIP limits, archive validation,
cross-project artifact rejection and reuse of stored bytes, with one negative test per rejection."""
from __future__ import annotations

import hashlib
import io
import json
import stat
import zipfile

import pytest
from alembic import command
from pydantic import SecretStr, ValidationError
from sqlalchemy import create_engine, text
from tests.conftest import alembic_config
from tests.helpers import KeyedClient
from tests.test_foundation_units import NOW

from tracex.api.app import create_app
from tracex.core.limits import Limits, load_limits, repo_root
from tracex.core.settings import Settings
from tracex.infrastructure.storage.objects import LocalObjectStore, ObjectUnavailable
from tracex.modules.identity import sessions
from tracex.modules.ingestion.service import stored_ref
from tracex.modules.ingestion.validators.archive import ArchiveRejected, validate_zip
from tracex.security.session_policy import COOKIE_NAME, csrf_for, hash_token

ORIGIN = "https://localhost"
SECRET = "u" * 40
MIB = 1024 * 1024


def zip_bytes(files: dict[str, bytes], compression: int = zipfile.ZIP_STORED) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", compression=compression) as z:
        for name, body in files.items():
            # A fixed entry timestamp. writestr stamps the current time, so two calls a second apart
            # returned different bytes and any test that built an intent from one call and uploaded
            # another call's bytes failed on the digest.
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = compression
            z.writestr(info, body)
    return b.getvalue()


def patch_central(blob: bytes, name: bytes, *, flags: int | None = None, uncompressed: int | None = None) -> bytes:
    """Rewrite one central-directory record: the header fields an archive can lie about."""
    data = bytearray(blob)
    at = 0
    while True:
        at = data.find(b"PK\x01\x02", at)
        assert at >= 0, "central directory entry not found"
        name_length = int.from_bytes(data[at + 28:at + 30], "little")
        if bytes(data[at + 46:at + 46 + name_length]) == name:
            if flags is not None:
                data[at + 8:at + 10] = flags.to_bytes(2, "little")
            if uncompressed is not None:
                data[at + 24:at + 28] = uncompressed.to_bytes(4, "little")
            return bytes(data)
        at += 4


def symlink_zip() -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        info = zipfile.ZipInfo("link.js")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        z.writestr(info, "/etc/passwd")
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
        # KeyedClient: A2 requires an Idempotency-Key on every side-effect mutation, and these tests are not about that.
        client = KeyedClient(app, base_url=ORIGIN)
        client.cookies.set(COOKIE_NAME, token)
        return client, {"Origin": ORIGIN, "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(token))}

    yield eng, store, login
    eng.dispose()


def project_with_asset(client: KeyedClient, headers: dict[str, str], name: str = "p") -> tuple[str, str]:
    pid = client.post("/v1/projects", json={"name": name}, headers=headers).json()["id"]
    aid = client.post(f"/v1/projects/{pid}/assets", json={"identifier": "repo"}, headers=headers).json()["id"]
    return pid, aid


def start_upload(client: KeyedClient, headers: dict[str, str], pid: str, aid: str, data: bytes) -> str:
    r = client.post(f"/v1/projects/{pid}/upload-intents", headers=headers,
                    json={"asset_id": aid, "expected_size": len(data), "expected_digest": hashlib.sha256(data).hexdigest()})
    assert r.status_code == 201, r.text
    intent_id = r.json()["id"]
    assert client.put(r.json()["upload_url"], headers=headers, content=data).status_code == 204
    return intent_id


def upload_and_finalize(client: KeyedClient, headers: dict[str, str], pid: str, aid: str, data: bytes):
    intent_id = start_upload(client, headers, pid, aid, data)
    return intent_id, client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers, json={"intent_id": intent_id})


# --- the approved limits are the approved numbers ------------------------------------------------


def test_approved_zip_limits_are_the_approved_numbers() -> None:
    limits = load_limits()
    assert limits.zip_max_compressed_bytes == 50 * MIB
    assert limits.zip_max_expanded_bytes == 250 * MIB
    assert limits.zip_max_entries == 10_000
    # The same numbers the plan approves and ADR-016 records, read from the one config file.
    on_disk = json.loads((repo_root() / "configs" / "limits.json").read_text())
    assert (on_disk["zip_max_compressed_bytes"], on_disk["zip_max_expanded_bytes"], on_disk["zip_max_entries"]) == (
        50 * MIB, 250 * MIB, 10_000)


def test_compressed_limit_rejects_a_larger_declared_upload(env) -> None:
    _, _, login = env
    client, headers = login("a")
    pid, aid = project_with_asset(client, headers)
    r = client.post(f"/v1/projects/{pid}/upload-intents", headers=headers,
                    json={"asset_id": aid, "expected_size": 50 * MIB + 1, "expected_digest": "0" * 64})
    assert r.status_code == 413


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"not a zip at all", "not_a_zip"),
        (zip_bytes({"/etc/passwd": b"x"}), "unsafe_path"),
        (zip_bytes({"../escape.js": b"x"}), "unsafe_path"),
        (zip_bytes({"a\\b.js": b"x"}), "unsafe_path"),
        (zip_bytes({"~root.js": b"x"}), "unsafe_path"),
        (symlink_zip(), "special_entry"),
        (patch_central(zip_bytes({"a.js": b"x"}), b"a.js", flags=0x1), "encrypted_entry"),
        (zip_bytes({"A.js": b"1", "a.js": b"2"}), "duplicate_path"),
    ],
)
def test_archive_rejections_close_the_intent(env, data: bytes, code: str) -> None:
    eng, store, login = env
    client, headers = login("a")
    pid, aid = project_with_asset(client, headers)
    intent_id, final = upload_and_finalize(client, headers, pid, aid, data)
    assert final.status_code == 422
    assert final.json()["code"] == "archive_rejected" and final.json()["message"] == f"Archive rejected: {code}"
    with eng.connect() as c:
        assert c.execute(text("SELECT state FROM upload_intents WHERE id=:i"), {"i": intent_id}).scalar_one() == "rejected"
        assert c.execute(text("SELECT count(*) FROM audit_events WHERE event_type='upload.reject' AND target_id=:t"),
                         {"t": f"{intent_id}:{code}"}).scalar_one() == 1
        assert c.execute(text("SELECT count(*) FROM artifact_versions")).scalar_one() == 0
    # A rejected intent is closed for good: it cannot be finalized or uploaded into again.
    assert client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers,
                       json={"intent_id": intent_id}).status_code == 409
    assert client.put(f"/v1/projects/{pid}/upload-intents/{intent_id}/content", headers=headers, content=data).status_code == 409


def test_too_many_entries_is_rejected(env) -> None:
    _, _, login = env
    client, headers = login("a")
    pid, aid = project_with_asset(client, headers)
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for i in range(load_limits().zip_max_entries + 1):
            z.writestr(f"f{i}.js", b"")
    _, final = upload_and_finalize(client, headers, pid, aid, b.getvalue())
    assert final.status_code == 413 and final.json()["message"] == "Archive rejected: too_many_entries"


def test_expanded_size_limit_is_enforced(env) -> None:
    """A header that claims more than the expanded cap is rejected without expanding anything."""
    _, _, login = env
    client, headers = login("a")
    pid, aid = project_with_asset(client, headers)
    lying = patch_central(zip_bytes({"big.js": b"x" * 100}), b"big.js", uncompressed=250 * MIB + 1)
    _, final = upload_and_finalize(client, headers, pid, aid, lying)
    assert final.status_code == 413 and final.json()["message"] == "Archive rejected: expanded_too_large"


def test_size_mismatch_between_header_and_content_is_rejected(env) -> None:
    _, _, login = env
    client, headers = login("a")
    pid, aid = project_with_asset(client, headers)
    lying = patch_central(zip_bytes({"a.js": b"0123456789"}), b"a.js", uncompressed=20)
    _, final = upload_and_finalize(client, headers, pid, aid, lying)
    assert final.status_code == 422 and final.json()["message"] == "Archive rejected: size_mismatch"


def test_compression_ratio_limit_is_enforced(env) -> None:
    _, _, login = env
    client, headers = login("a")
    pid, aid = project_with_asset(client, headers)
    _, final = upload_and_finalize(client, headers, pid, aid, zip_bytes({"zeros.js": b"\0" * (4 * MIB)}, zipfile.ZIP_DEFLATED))
    assert final.status_code == 413 and final.json()["message"] == "Archive rejected: compression_ratio"


def test_an_archive_over_a_limit_answers_the_limit_code_not_unprocessable(env) -> None:
    """The same limit answers 413 at intent creation and here, so a client sees one code for one condition."""
    _, _, login = env
    client, headers = login("a")
    pid, aid = project_with_asset(client, headers)
    lying = patch_central(zip_bytes({"big.js": b"x" * 100}), b"big.js", uncompressed=250 * MIB + 1)
    intent_id, final = upload_and_finalize(client, headers, pid, aid, lying)
    assert final.status_code == 413 and final.json()["code"] == "limit_exceeded"
    assert final.json()["message"] == "Archive rejected: expanded_too_large"
    # A size rejection still closes the intent: the record of the attempt is the point.
    assert client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers,
                       json={"intent_id": intent_id}).status_code == 409


def test_a_content_problem_answers_the_archive_code(env) -> None:
    _, _, login = env
    client, headers = login("a")
    pid, aid = project_with_asset(client, headers)
    _, final = upload_and_finalize(client, headers, pid, aid, b"not a zip at all")
    assert final.status_code == 422 and final.json()["code"] == "archive_rejected"


def test_validator_enforces_tightened_limits() -> None:
    """The boundaries are read from Limits, so a tighter configuration is enforced the same way."""
    data = zip_bytes({"a.js": b"1" * 500})
    tight = load_limits().model_copy(update={"zip_max_expanded_bytes": 100})
    with pytest.raises(ArchiveRejected) as exc:
        validate_zip(data, tight)
    assert exc.value.code == "expanded_too_large"
    small = load_limits().model_copy(update={"zip_max_compressed_bytes": 10})
    with pytest.raises(ArchiveRejected) as exc2:
        validate_zip(data, small)
    assert exc2.value.code == "compressed_too_large"


# --- digest pinning ------------------------------------------------------------------------------


def test_an_upload_never_hands_the_whole_body_to_the_store(env, monkeypatch) -> None:
    """The content PUT stores through ``put_stream``; a store whose ``put`` refuses must not stop an upload.

    Before the spool change the route built the body in memory and called ``store.put(key, body)``. This is the
    route-level evidence for that change: with ``put`` disabled the same upload succeeds, and finalize pins the digest
    it recomputes from the stored bytes.
    """
    eng, store, login = env
    client, headers = login("a")
    pid, aid = project_with_asset(client, headers)
    data = zip_bytes({"app.js": b"const a = 1;\n"})

    def refuse(*_args, **_kwargs):
        raise AssertionError("the upload route called put() with the whole body")

    monkeypatch.setattr(LocalObjectStore, "put", refuse)
    _, final = upload_and_finalize(client, headers, pid, aid, data)
    assert final.status_code == 201, final.text
    with eng.connect() as c:
        row = c.execute(text("SELECT object_key, object_version, digest, size_bytes FROM artifact_versions")).one()
    assert row.digest == hashlib.sha256(data).hexdigest() and row.size_bytes == len(data)
    assert store.get(row.object_key, row.object_version) == data


def test_finalize_pins_the_digest_of_the_stored_bytes(env) -> None:
    eng, store, login = env
    client, headers = login("a")
    pid, aid = project_with_asset(client, headers)
    data = zip_bytes({"a.js": b"x=1"})
    intent_id, final = upload_and_finalize(client, headers, pid, aid, data)
    assert final.status_code == 201 and final.json()["reused"] is False
    with eng.connect() as c:
        row = c.execute(text("SELECT object_key, object_version, digest, size_bytes FROM artifact_versions")).one()
    assert row.digest == hashlib.sha256(data).hexdigest() and row.size_bytes == len(data)
    assert store.get(row.object_key, row.object_version) == data
    # A repeated upload to the same URL cannot change the reviewed bytes.
    assert client.put(f"/v1/projects/{pid}/upload-intents/{intent_id}/content", headers=headers, content=data).status_code == 409
    assert client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers,
                       json={"intent_id": intent_id}).status_code == 409


def test_substituted_stored_bytes_are_rejected(env) -> None:
    """Object substitution after the upload: the digest is recomputed from the stored bytes, not trusted."""
    eng, store, login = env
    client, headers = login("a")
    pid, aid = project_with_asset(client, headers)
    data = zip_bytes({"a.js": b"x=1"})
    intent_id = start_upload(client, headers, pid, aid, data)
    with eng.connect() as c:
        row = c.execute(text("SELECT object_key, object_version FROM upload_intents WHERE id=:i"),
                        {"i": intent_id}).one()
        ref = stored_ref(str(row.object_key), row.object_version)
        key, version = ref.key, ref.version
    stored = store.root / key / version
    stored.chmod(0o640)
    stored.write_bytes(zip_bytes({"a.js": b"tampered"}))
    final = client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers, json={"intent_id": intent_id})
    assert final.status_code == 422 and final.json()["message"] == "Archive rejected: digest_mismatch"


def test_missing_stored_object_is_rejected(env) -> None:
    eng, store, login = env
    client, headers = login("a")
    pid, aid = project_with_asset(client, headers)
    data = zip_bytes({"a.js": b"x=1"})
    intent_id = start_upload(client, headers, pid, aid, data)
    with eng.connect() as c:
        row = c.execute(text("SELECT object_key, object_version FROM upload_intents WHERE id=:i"),
                        {"i": intent_id}).one()
        ref = stored_ref(str(row.object_key), row.object_version)
        key, version = ref.key, ref.version
    (store.root / key / version).unlink()
    final = client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers, json={"intent_id": intent_id})
    assert final.status_code == 422 and final.json()["message"] == "Archive rejected: object_missing"


def test_repeated_put_for_one_intent_stores_one_object(env) -> None:
    eng, store, login = env
    client, headers = login("a")
    pid, aid = project_with_asset(client, headers)
    data = zip_bytes({"a.js": b"x=1"})
    intent_id = start_upload(client, headers, pid, aid, data)
    url = f"/v1/projects/{pid}/upload-intents/{intent_id}/content"
    assert client.put(url, headers=headers, content=data).status_code == 204
    keys = store.list_keys(f"projects/{pid}")
    assert len(keys) == 1
    assert len([p for p in (store.root / keys[0]).iterdir() if p.is_file()]) == 1
    assert client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers,
                       json={"intent_id": intent_id}).status_code == 201


# --- cross-project artifact rejection ------------------------------------------------------------


def test_intent_from_another_project_cannot_be_used(env) -> None:
    _, _, login = env
    client, headers = login("a")
    mine, my_asset = project_with_asset(client, headers, "mine")
    other, other_asset = project_with_asset(client, headers, "other")
    data = zip_bytes({"a.js": b"x=1"})
    foreign_intent = start_upload(client, headers, other, other_asset, data)
    assert client.post(f"/v1/projects/{mine}/artifacts/finalize", headers=headers,
                       json={"intent_id": foreign_intent}).status_code == 404
    assert client.put(f"/v1/projects/{mine}/upload-intents/{foreign_intent}/content", headers=headers,
                      content=data).status_code == 404
    assert client.post(f"/v1/projects/{mine}/upload-intents", headers=headers,
                       json={"asset_id": other_asset, "expected_size": len(data),
                             "expected_digest": hashlib.sha256(data).hexdigest()}).status_code == 404
    # The owning project can still finalize its own intent.
    assert client.post(f"/v1/projects/{other}/artifacts/finalize", headers=headers,
                       json={"intent_id": foreign_intent}).status_code == 201


def test_cross_account_intent_is_not_found(env) -> None:
    _, _, login = env
    a, ha = login("a")
    b, hb = login("b")
    pid, aid = project_with_asset(a, ha)
    data = zip_bytes({"a.js": b"x=1"})
    intent_id = start_upload(a, ha, pid, aid, data)
    assert b.post(f"/v1/projects/{pid}/artifacts/finalize", headers=hb, json={"intent_id": intent_id}).status_code == 404


# --- reuse of stored bytes -----------------------------------------------------------------------


def test_identical_bytes_are_stored_once_and_reused(env) -> None:
    eng, store, login = env
    client, headers = login("a")
    pid, aid = project_with_asset(client, headers)
    other_asset = client.post(f"/v1/projects/{pid}/assets", json={"identifier": "second"}, headers=headers).json()["id"]
    data = zip_bytes({"a.js": b"same bytes"})
    _, first = upload_and_finalize(client, headers, pid, aid, data)
    _, second = upload_and_finalize(client, headers, pid, other_asset, data)
    assert first.status_code == 201 and second.status_code == 201
    assert first.json()["reused"] is False and second.json()["reused"] is True
    with eng.connect() as c:
        rows = c.execute(text("SELECT object_key, object_version, digest FROM artifact_versions ORDER BY created_at")).all()
    assert len(rows) == 2
    assert (rows[0].object_key, rows[0].object_version) == (rows[1].object_key, rows[1].object_version)
    # One copy of the bytes on disk, and the second upload never wrote its own.
    assert len(store.list_keys(f"projects/{pid}")) == 1
    assert store.get(rows[1].object_key, rows[1].object_version) == data


def test_bytes_are_never_reused_across_projects(env) -> None:
    _, store, login = env
    client, headers = login("a")
    first, first_asset = project_with_asset(client, headers, "first")
    second, second_asset = project_with_asset(client, headers, "second")
    data = zip_bytes({"a.js": b"same bytes"})
    upload_and_finalize(client, headers, first, first_asset, data)
    _, final = upload_and_finalize(client, headers, second, second_asset, data)
    assert final.status_code == 201 and final.json()["reused"] is False
    assert len(store.list_keys(f"projects/{first}")) == 1
    assert len(store.list_keys(f"projects/{second}")) == 1


def test_limits_module_rejects_negative_purge_grace() -> None:
    with pytest.raises(ValidationError):
        Limits.model_validate({**load_limits().model_dump(by_alias=True), "project_purge_grace_seconds": -1})


def test_stored_object_is_read_only(env) -> None:
    _, store, login = env
    client, headers = login("a")
    pid, aid = project_with_asset(client, headers)
    upload_and_finalize(client, headers, pid, aid, zip_bytes({"a.js": b"x=1"}))
    keys = store.list_keys(f"projects/{pid}")
    files = [p for p in (store.root / keys[0]).iterdir() if p.is_file()]
    assert files and all(not (p.stat().st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)) for p in files)


# --- a store that cannot answer is not a rejected upload (TX-033) ---------------------------------


def test_a_store_that_cannot_take_the_bytes_leaves_the_intent_open(env, monkeypatch) -> None:  # noqa: F811
    """The store failing was a 422 and nothing else, so an upload the store could not take read as a refused one.

    Nothing was written and nothing is wrong with the upload: the answer is 503, retryable, and the intent is still
    ``pending`` so the same bytes can be sent again. A 422 would have told the person their archive was rejected.
    """
    _, store, login = env
    client, headers = login("store-put")
    pid, aid = project_with_asset(client, headers)
    data = b"PK-not-really"

    def unavailable(*_a: object, **_k: object) -> None:
        raise ObjectUnavailable("object store call failed: SlowDown")

    monkeypatch.setattr(store, "put_stream", unavailable)
    r = client.post(f"/v1/projects/{pid}/upload-intents", headers=headers,
                    json={"asset_id": aid, "expected_size": len(data), "expected_digest": hashlib.sha256(data).hexdigest()})
    assert r.status_code == 201, r.text
    intent_id, upload_url = r.json()["id"], r.json()["upload_url"]
    put = client.put(upload_url, headers=headers, content=data)
    assert put.status_code == 503, put.text
    assert put.json().get("retryable") is True
    with env[0].connect() as c:
        state = c.execute(text("SELECT state FROM upload_intents WHERE id=CAST(:i AS uuid)"), {"i": intent_id}).scalar_one()
    assert state == "pending"


def test_a_store_that_cannot_be_read_does_not_reject_the_intent(env, monkeypatch) -> None:  # noqa: F811
    """The worse half: a throttled read closed the intent as rejected, and a rejected intent can never be reused.

    The bytes were uploaded and are fine; the store simply would not answer. The finalize answers 503 and the intent
    stays ``pending``.
    """
    _, store, login = env
    client, headers = login("store-get")
    pid, aid = project_with_asset(client, headers)
    data = b"PK-not-really-either"
    intent_id = start_upload(client, headers, pid, aid, data)

    def unavailable(*_a: object, **_k: object) -> bytes:
        raise ObjectUnavailable("object store call failed: SlowDown")

    monkeypatch.setattr(store, "get_verified", unavailable)
    final = client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers, json={"intent_id": intent_id})
    assert final.status_code == 503, final.text
    assert final.json().get("retryable") is True
    with env[0].connect() as c:
        state = c.execute(text("SELECT state FROM upload_intents WHERE id=CAST(:i AS uuid)"), {"i": intent_id}).scalar_one()
    assert state == "pending", "a store that could not be read closed the intent as rejected"
