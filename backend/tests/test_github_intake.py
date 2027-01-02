"""GitHub intake at a pinned commit: the archive is read as an upload is, and gives the same snapshot (G1 parity)."""
from __future__ import annotations

import hashlib
import io
import zipfile

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import text
from tests.conftest import TOOL_ROOT
from tests.helpers import KeyedClient
from tests.test_api_flow import ORIGIN, SECRET, env, fixture_zip, needs_semgrep, zip_bytes  # noqa: F401
from tests.test_foundation_units import NOW

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.deterministic.catalog import load_registry
from tracex.engine.run import Attempt, process_job
from tracex.infrastructure.jobs import leases
from tracex.modules.github_intake.archive import unwrap_and_normalise
from tracex.modules.github_intake.client import (
    AccessRevoked,
    ArchiveTooLarge,
    GitHubUnavailable,
    HttpGitHubClient,
    RefListing,
    RefNotFound,
    Repository,
    RepositoryNotGranted,
    StubGitHubClient,
)
from tracex.modules.identity import sessions
from tracex.modules.ingestion.snapshot import extract_zip
from tracex.security.session_policy import COOKIE_NAME, csrf_for, hash_token

SHA = "a" * 40
FILES = {"src/app.js": b"const a = 1;\n", "package.json": b'{"name": "x"}\n', "README.md": b"hello\n"}


def wrapped(files: dict[str, bytes], prefix: str = f"acme-web-{SHA[:7]}") -> bytes:
    return zip_bytes({f"{prefix}/{k}": v for k, v in files.items()})


@pytest.fixture
def world(env, tmp_path):  # noqa: F811
    eng, store, login = env
    stub = StubGitHubClient({"111": [Repository(1, "acme/web", True, "main")]},
                            commits={("acme/web", "main"): SHA, ("acme/web", "HEAD"): SHA, ("acme/web", SHA): SHA},
                            archives={("acme/web", SHA): wrapped(FILES)})
    app = create_app(eng, Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                                   secret_store_dir=tmp_path / "sec3"), load_limits(), clock=lambda: NOW, store=store, github=stub)

    def as_account(subject):
        with eng.begin() as c:
            acc = c.execute(text("INSERT INTO accounts(email) VALUES (:s || '@i.test') RETURNING id"), {"s": subject}).scalar_one()
            tok = sessions.create_session(c, acc, NOW, 3600)
        cl = KeyedClient(app, base_url=ORIGIN)
        cl.cookies.set(COOKIE_NAME, tok)
        return cl, {"Origin": ORIGIN, "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(tok))}

    def ready(subject="a"):
        cl, h = as_account(subject)
        cid = cl.post("/v1/github/installations", json={"installation_id": "111"}, headers=h).json()["id"]
        pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
        aid = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": "repo"}, headers=h).json()["id"]
        return cl, h, cid, pid, aid

    return eng, store, stub, ready


def intake(cl, h, pid, aid, cid, key="intake-key-1", **over):
    body = {"asset_id": aid, "github_connection_id": cid, "repository": "acme/web", **over}
    return cl.post(f"/v1/projects/{pid}/github-intakes", json=body, headers={**h, "Idempotency-Key": key})


def test_archive_normalisation_streams_entries_and_preserves_the_exact_bytes(monkeypatch):
    from tracex.modules.ingestion.validators.archive import STREAM_CHUNK

    files = {"large.bin": hashlib.shake_256(b"fixture").digest(STREAM_CHUNK + 1), "empty": b""}
    expected = io.BytesIO()
    with zipfile.ZipFile(expected, "w") as archive:
        for name, body in sorted(files.items()):
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, body)

    original = zipfile.ZipExtFile.read

    def bounded_read(stream, size=-1):
        assert 0 < size <= STREAM_CHUNK
        return original(stream, size)

    monkeypatch.setattr(zipfile.ZipExtFile, "read", bounded_read)
    assert unwrap_and_normalise(wrapped(files), load_limits()) == expected.getvalue()


def test_the_wrapper_is_removed_and_the_bytes_depend_only_on_the_files():
    limits = load_limits()
    a = unwrap_and_normalise(wrapped(FILES), limits)
    b = unwrap_and_normalise(wrapped(dict(reversed(list(FILES.items()))), prefix="other-name-123"), limits)
    assert a == b
    assert sorted(zipfile.ZipFile(io.BytesIO(a)).namelist()) == sorted(FILES)
    plain = unwrap_and_normalise(zip_bytes(FILES), limits)
    assert plain == a  # an upload of the same files normalises to the same bytes as the GitHub archive


def test_a_github_archive_and_an_upload_of_the_same_files_give_one_snapshot(tmp_path):
    limits = load_limits()
    from_github = extract_zip(unwrap_and_normalise(wrapped(FILES), limits), tmp_path / "g", limits)
    from_upload = extract_zip(zip_bytes(FILES), tmp_path / "u", limits)
    assert from_github.normalized_digest == from_upload.normalized_digest
    assert sorted((f.path, f.digest) for f in from_github.files) == sorted((f.path, f.digest) for f in from_upload.files)


def test_an_unsafe_github_archive_is_refused_like_an_upload():
    from tracex.modules.ingestion.validators.archive import ArchiveRejected
    with pytest.raises(ArchiveRejected):
        unwrap_and_normalise(zip_bytes({"x-y-1/../escape.js": b"1"}), load_limits())
    with pytest.raises(ArchiveRejected):
        unwrap_and_normalise(zip_bytes({}), load_limits())


def test_import_stores_the_pinned_commit_and_reuses_the_bytes(world):
    eng, store, stub, ready = world
    cl, h, cid, pid, aid = ready()
    r = intake(cl, h, pid, aid, cid)
    assert r.status_code == 201, r.text
    assert r.json()["commit"] == SHA and r.json()["ref"] == "HEAD" and r.json()["reused"] is False
    again = intake(cl, h, pid, aid, cid, key="intake-key-2", ref="main")
    assert again.json()["reused"] is True and again.json()["commit"] == SHA
    with eng.connect() as c:
        rows = c.execute(text("SELECT digest, object_key, provenance FROM artifact_versions ORDER BY created_at")).all()
    assert len(rows) == 2 and rows[0].digest == rows[1].digest and rows[0].object_key == rows[1].object_key
    assert rows[0].provenance["github"]["commit"] == SHA and rows[0].provenance["github"]["repository"] == "acme/web"


def test_import_refuses_what_it_should(world):
    eng, store, stub, ready = world
    cl, h, cid, pid, aid = ready()
    assert intake(cl, h, pid, aid, cid, repository="acme/other").json()["code"] == "github_repository_not_granted"
    assert intake(cl, h, pid, aid, cid, ref="nope").json()["code"] == "github_ref_not_found"
    for bad in ("https://github.com/acme/web", "acme", "a/b/c", "../x"):
        assert intake(cl, h, pid, aid, cid, repository=bad).status_code == 422
    assert intake(cl, h, pid, aid, cid, ref="a b").status_code == 422
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM artifact_versions")).scalar_one() == 0


def test_import_is_scoped_to_the_callers_project_asset_and_installation(world):
    eng, store, stub, ready = world
    a, ha, cid, pid, aid = ready("a")
    b, hb, _, _, _ = ready("b")
    assert intake(b, hb, pid, aid, cid).status_code == 404  # another account's project
    bcid = b.get("/v1/github/installations").json()["items"][0]["id"]
    bpid = b.get("/v1/projects").json()["items"][0]["id"]
    assert intake(b, hb, bpid, aid, bcid).status_code == 404  # another project's asset
    baid = b.get(f"/v1/projects/{bpid}/assets").json()["items"][0]["id"]
    assert intake(b, hb, bpid, baid, cid).status_code == 404  # another account's installation


def test_revoked_access_during_import_is_recorded_and_stops_further_calls(world):
    eng, store, stub, ready = world
    cl, h, cid, pid, aid = ready()
    stub.revoked.add("111")
    r = intake(cl, h, pid, aid, cid)
    assert r.status_code == 409 and r.json()["code"] == "github_access_revoked"
    with eng.connect() as c:
        assert c.execute(text("SELECT state FROM github_connections")).scalar_one() == "revoked"
        assert c.execute(text("SELECT count(*) FROM artifact_versions")).scalar_one() == 0
    n = len(stub.calls)
    assert intake(cl, h, pid, aid, cid, key="intake-key-9").status_code == 409
    assert len(stub.calls) == n


def test_the_stub_enforces_the_size_cap_it_is_given(world):
    eng, store, stub, ready = world
    cl, h, cid, pid, aid = ready()
    stub.archives[("acme/web", SHA)] = wrapped({"big.js": b"x" * 200})
    with pytest.raises(ArchiveTooLarge):
        stub.fetch_snapshot("111", "acme/web", "main", 10)


def test_idempotency_replays_and_a_new_payload_conflicts(world):
    eng, store, stub, ready = world
    cl, h, cid, pid, aid = ready()
    first = intake(cl, h, pid, aid, cid, key="same-intake-1")
    n = len(stub.calls)
    second = intake(cl, h, pid, aid, cid, key="same-intake-1")
    assert second.json() == first.json() and second.headers["Idempotency-Replayed"] == "true" and len(stub.calls) == n
    assert intake(cl, h, pid, aid, cid, key="same-intake-1", ref="main").status_code == 409


@needs_semgrep
def test_a_scan_of_a_github_import_matches_a_scan_of_the_same_upload(world):
    eng, store, stub, ready = world
    source = zipfile.ZipFile(io.BytesIO(fixture_zip("positive")))
    files = {n: source.read(n) for n in source.namelist() if not n.endswith("/")}
    files["package.json"] = b'{"name":"fixture","version":"1.0.0"}'
    stub.archives[("acme/web", SHA)] = wrapped(files)
    cl, h, cid, pid, aid = ready()
    assert intake(cl, h, pid, aid, cid).status_code == 201
    up_pid = cl.post("/v1/projects", json={"name": "u"}, headers=h).json()["id"]
    up_aid = cl.post(f"/v1/projects/{up_pid}/assets", json={"identifier": "repo"}, headers=h).json()["id"]
    data = zip_bytes(files)
    iid = cl.post(f"/v1/projects/{up_pid}/upload-intents", headers=h, json={
        "asset_id": up_aid, "expected_size": len(data), "expected_digest": hashlib.sha256(data).hexdigest()}).json()
    assert cl.put(iid["upload_url"], headers=h, content=data).status_code == 204
    assert cl.post(f"/v1/projects/{up_pid}/artifacts/finalize", headers=h, json={"intent_id": iid["id"]}).status_code == 201

    def reviewed(project, asset, key):
        sid = cl.post(f"/v1/projects/{project}/scans", json={"asset_id": asset}, headers={**h, "Idempotency-Key": key}).json()["scan_id"]
        with eng.begin() as c:
            job = leases.claim_next(c, "w1", NOW, 60)
        assert process_job(Attempt(
                               engine=eng,
                               job=job,
                               store=store,
                               reg=load_registry(),
                               limits=load_limits(),
                               tool_root=TOOL_ROOT,
                               now=NOW,
                           )) == "completed"
        rep = cl.get(f"/v1/projects/{project}/scans/{sid}/report").json()
        coverage = {entry["check_id"]: entry["state"] for entry in rep["coverage"]["records"]}
        assert coverage["CAP-WK-003-npm-lifecycle-script"] == "executed"
        return sorted((f["weakness_id"], f["priority"]) for f in rep["findings"])

    expected = reviewed(pid, aid, "scan-gh-0001")
    assert expected == reviewed(up_pid, up_aid, "scan-up-0001") != []
    assert reviewed(pid, aid, "scan-gh-0002") == expected
    assert reviewed(up_pid, up_aid, "scan-up-0002") == expected
    for project in (pid, up_pid):
        with eng.begin() as c:
            count, digests, versions = c.execute(
                text("SELECT count(rs.snapshot_id), count(DISTINCT ss.normalized_digest), count(DISTINCT ss.artifact_version_id) "
                     "FROM run_scopes rs JOIN source_snapshots ss ON ss.project_id=rs.project_id AND ss.id=rs.snapshot_id "
                     "WHERE rs.project_id=:p"), {"p": project}).one()
        assert (count, digests, versions) == (2, 1, 1)


# --- the real client against a fake transport ---------------------------------------------------

@pytest.fixture(scope="module")
def pem():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                  serialization.NoEncryption()).decode()


def _client(pem, handler):
    return HttpGitHubClient("6054458", pem[1], transport=httpx.MockTransport(handler))


def _routes(token_status=201, commit_status=200, zip_status=200, body=b"PK-bytes"):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/access_tokens"):
            import json
            sent = json.loads(request.content)
            assert sent["repositories"] == ["web"] and sent["permissions"] == {"contents": "read", "metadata": "read"}
            return httpx.Response(token_status, json={"token": "ghs_x"})
        assert request.headers["authorization"] == "Bearer ghs_x"
        if "/commits/" in path:
            return httpx.Response(commit_status, json={"sha": SHA})
        assert path == f"/repos/acme/web/zipball/{SHA}"
        return httpx.Response(zip_status, content=body)
    return handler


def test_http_client_pins_the_commit_before_downloading(pem):
    got = _client(pem, _routes()).fetch_snapshot("111", "acme/web", "main", 1024)
    assert got.commit == SHA and got.data == b"PK-bytes"


@pytest.mark.parametrize("kw,exc", [({"token_status": 422}, RepositoryNotGranted), ({"commit_status": 404}, RefNotFound),
                                    ({"zip_status": 404}, RefNotFound)])
def test_http_client_maps_failures(pem, kw, exc):
    with pytest.raises(exc):
        _client(pem, _routes(**kw)).fetch_snapshot("111", "acme/web", "main", 1024)


def test_http_client_stops_a_download_over_the_cap(pem):
    with pytest.raises(ArchiveTooLarge):
        _client(pem, _routes(body=b"x" * 5000)).fetch_snapshot("111", "acme/web", "main", 1000)


def _refusing(status: int, headers: dict[str, str] | None = None, message: str = ""):
    """A transport whose token call succeeds and whose every later call gets ``status``."""
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/access_tokens"):
            return httpx.Response(201, json={"token": "ghs_x"})
        return httpx.Response(status, headers=headers or {}, json={"message": message})
    return handler


def test_http_client_lists_the_apps_installations(pem):
    """App-level, with the App JWT and no installation token: what the discovery screen offers."""
    def handler(request):
        assert request.url.path == "/app/installations"
        assert request.headers["authorization"].startswith("Bearer ey")
        return httpx.Response(200, json=[
            {"id": 111, "permissions": {"contents": "read", "metadata": "read"}, "suspended_at": None,
             "account": {"login": "Ibrahim-Al-Jid", "id": 1, "type": "User"}},
            {"id": 222, "permissions": {"contents": "read"}, "suspended_at": "2026-12-01T00:00:00Z",
             "account": {"login": "some-org", "id": 2, "type": "Organization"}}])

    found = _client(pem, handler).list_installations()
    assert [i.installation_id for i in found] == ["111", "222"]
    assert found[0].suspended is False and found[1].suspended is True
    assert found[0].permissions == {"contents": "read", "metadata": "read"}
    assert (found[0].account_login, found[0].account_type) == ("Ibrahim-Al-Jid", "User")
    assert (found[1].account_login, found[1].account_type) == ("some-org", "Organization")


def test_http_client_lists_the_branches_and_tags_of_one_repository(pem):
    def handler(request):
        path = request.url.path
        if path.endswith("/access_tokens"):
            return httpx.Response(201, json={"token": "ghs_x"})
        assert request.headers["authorization"] == "Bearer ghs_x"
        if path == "/repos/acme/web/branches":
            return httpx.Response(200, json=[{"name": "main"}, {"name": "dev"}])
        assert path == "/repos/acme/web/tags"
        return httpx.Response(200, json=[{"name": "v1.0.0"}])

    got = _client(pem, handler).list_refs("111", "acme/web")
    assert got == RefListing(("main", "dev"), ("v1.0.0",))


def test_http_client_resolves_a_ref_to_its_commit_without_downloading_anything(pem):
    seen = []

    def handler(request):
        seen.append(request.url.path)
        if request.url.path.endswith("/access_tokens"):
            return httpx.Response(201, json={"token": "ghs_x"})
        assert request.url.path == "/repos/acme/web/commits/main"
        return httpx.Response(200, json={"sha": SHA,
                                         "commit": {"author": {"date": "2026-11-01T00:00:00Z"},
                                                    "committer": {"date": "2026-12-04T07:21:38Z"}}})

    resolved = _client(pem, handler).resolve_ref("111", "acme/web", "main")
    assert (resolved.commit, resolved.committed_at) == (SHA, "2026-12-04T07:21:38Z")
    assert not any("zipball" in p for p in seen)


@pytest.mark.parametrize("status", [404, 422])
def test_http_client_resolve_maps_a_missing_ref(pem, status):
    def handler(request):
        if request.url.path.endswith("/access_tokens"):
            return httpx.Response(201, json={"token": "ghs_x"})
        return httpx.Response(status, json={"message": "Not Found"})

    with pytest.raises(RefNotFound):
        _client(pem, handler).resolve_ref("111", "acme/web", "nope")


def test_http_client_resolve_refuses_a_ref_that_could_walk_the_route(pem):
    def handler(request):
        raise AssertionError("no call should be made for a ref that is a path")

    with pytest.raises(RefNotFound):
        _client(pem, handler).resolve_ref("111", "acme/web", "../../app/installations")


@pytest.mark.parametrize("headers,message", [
    ({"x-ratelimit-remaining": "0"}, ""),
    ({"retry-after": "60"}, ""),
    ({}, "You have exceeded a secondary rate limit. Please wait a few minutes before you try again."),
    ({}, "You have triggered an abuse detection mechanism. Please wait a few minutes before you try again."),
])
def test_a_rate_limited_403_is_unavailable_not_a_revocation(pem, headers, message):
    """GitHub answers a rate limit with 403. Reading that as a revocation marked the installation revoked for good
    (service.py stores ``state='revoked'`` and stops asking), when the access comes back by itself in an hour."""
    with pytest.raises(GitHubUnavailable):
        _client(pem, _refusing(403, headers, message)).fetch_snapshot("111", "acme/web", "main", 1024)


@pytest.mark.parametrize("status", [403, 401])
def test_a_403_without_rate_limit_evidence_is_still_a_revocation(pem, status):
    """The refusal the app gets when the installation was removed or its permissions narrowed, and the 401 that was
    already read as revoked. Narrowing the 403 must not lose these."""
    with pytest.raises(AccessRevoked):
        _client(pem, _refusing(status, {}, "Resource not accessible by integration")).fetch_snapshot(
            "111", "acme/web", "main", 1024)


def test_a_404_on_the_installation_is_still_a_revocation(pem):
    """A 404 on the installation itself is how GitHub says the installation is gone; it is read through the same
    helper, and a 404 on the commits or the archive call stays a missing ref."""
    with pytest.raises(AccessRevoked):
        _client(pem, _refusing(404, {}, "Not Found")).get_installation("111")


def test_a_ref_with_a_slash_is_quoted_into_the_commit_url(pem):
    """A branch named ``feature/login`` went into the path as two segments, so GitHub answered 404 and a real branch
    was reported as a missing ref."""
    urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        urls.append(str(request.url))
        if request.url.path.endswith("/access_tokens"):
            return httpx.Response(201, json={"token": "ghs_x"})
        if "/commits/" in request.url.path:
            return httpx.Response(200, json={"sha": SHA})
        return httpx.Response(200, content=b"PK-bytes")

    assert _client(pem, handler).fetch_snapshot("111", "acme/web", "feature/login", 1024).commit == SHA
    commit_url = next(u for u in urls if "/commits/" in u)
    assert "commits/feature%2Flogin" in commit_url


@pytest.mark.parametrize("full_name,ref", [("acme/web", "../.."), ("acme/web", "main/../../app"), ("acme/..", "main"),
                                           ("acme/web", "   ")])
def test_a_ref_or_repository_that_could_walk_the_route_is_refused_before_any_call(pem, full_name, ref):
    """The API's own pattern for the ref accepts "." and "/", so nothing upstream refuses these: a ref of ``../..``
    would address a different route with the installation token."""
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(201, json={"token": "ghs_x"})

    with pytest.raises((RefNotFound, RepositoryNotGranted)):
        _client(pem, handler).fetch_snapshot("111", full_name, ref, 1024)
    assert calls == []  # refused before the token was even asked for


def test_no_database_connection_is_held_while_github_is_called(world):
    """The fetch is the slow part. While it runs the request must hold no connection, so no transaction can sit idle
    behind it (the limit #119 documented). The stub reports how many connections are checked out at each call."""
    eng, store, stub, ready = world
    cl, h, cid, pid, aid = ready()
    seen: list[int] = []
    original = stub.fetch_snapshot

    def watching(*args, **kwargs):
        seen.append(eng.pool.checkedout())
        return original(*args, **kwargs)

    stub.fetch_snapshot = watching
    r = intake(cl, h, pid, aid, cid)
    assert r.status_code == 201, r.text
    assert seen == [0]
    stub.fetch_snapshot = original


def test_a_failed_fetch_leaves_no_row_and_a_retry_with_the_same_key_works(world):
    eng, store, stub, ready = world
    cl, h, cid, pid, aid = ready()
    assert intake(cl, h, pid, aid, cid, key="k-retry-1", ref="nope").json()["code"] == "github_ref_not_found"
    assert intake(cl, h, pid, aid, cid, key="k-retry-1", ref="nope").json()["code"] == "github_ref_not_found"
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM artifact_versions")).scalar_one() == 0
        assert c.execute(text("SELECT count(*) FROM idempotency_records WHERE action='github_intake.import'")).scalar_one() == 0


def test_two_requests_with_one_key_that_both_fetched_write_once(world):
    """Both pass the first check before either has recorded; the second must replay, not write a second artifact."""
    eng, store, stub, ready = world
    cl, h, cid, pid, aid = ready()
    original = stub.fetch_snapshot
    inner: list = []

    def racing(*args, **kwargs):
        if not inner:  # the first request's fetch: a second request with the same key completes inside it
            inner.append(None)
            inner[0] = intake(cl, h, pid, aid, cid, key="k-race-1")
        return original(*args, **kwargs)

    stub.fetch_snapshot = racing
    first = intake(cl, h, pid, aid, cid, key="k-race-1")
    stub.fetch_snapshot = original
    assert inner[0].status_code == 201 and first.status_code == 201 and first.json() == inner[0].json()
    assert first.headers.get("Idempotency-Replayed") == "true"
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM artifact_versions")).scalar_one() == 1
