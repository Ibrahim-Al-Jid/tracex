"""GitHub installation routes and the read-only client seam, all offline."""
from __future__ import annotations

import base64
import json

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from pydantic import SecretStr
from sqlalchemy import text
from tests.helpers import KeyedClient
from tests.test_api_flow import ORIGIN, SECRET, env  # noqa: F401
from tests.test_foundation_units import NOW

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.modules.github_intake.client import (
    AccessRevoked,
    GitHubUnavailable,
    HttpGitHubClient,
    RefListing,
    Repository,
    StubGitHubClient,
    app_jwt,
    normalise_pem,
)
from tracex.modules.identity import sessions
from tracex.security.session_policy import COOKIE_NAME, csrf_for, hash_token

REPOS = [Repository(1, "acme/web", True, "main"), Repository(2, "acme/api", False, "develop")]


@pytest.fixture
def stubbed(env, fresh_db_url, tmp_path):  # noqa: F811
    eng, store, login = env
    stub = StubGitHubClient({"111": REPOS, "222": []}, account=("ibrahim-al-jid", "User"))
    app = create_app(eng, Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                                   secret_store_dir=tmp_path / "sec2"), load_limits(), clock=lambda: NOW, store=store, github=stub)
    def as_account(subject):
        with eng.begin() as c:
            acc = c.execute(text("INSERT INTO accounts(email) VALUES (:s || '@g.test') RETURNING id"), {"s": subject}).scalar_one()
            tok = sessions.create_session(c, acc, NOW, 3600)
        cl = KeyedClient(app, base_url=ORIGIN)
        cl.cookies.set(COOKIE_NAME, tok)
        return cl, {"Origin": ORIGIN, "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(tok))}

    return eng, stub, as_account


def test_register_list_and_repositories(stubbed):
    eng, stub, as_account = stubbed
    cl, h = as_account("a")
    r = cl.post("/v1/github/installations", json={"installation_id": "111"}, headers=h)
    assert r.status_code == 201, r.text
    assert r.json()["state"] == "active" and r.json()["permissions"] == {"contents": "read", "metadata": "read"}
    cid = r.json()["id"]
    assert [i["installation_id"] for i in cl.get("/v1/github/installations").json()["items"]] == ["111"]
    repos = cl.get(f"/v1/github/installations/{cid}/repositories")
    assert repos.status_code == 200
    assert [x["full_name"] for x in repos.json()["items"]] == ["acme/web", "acme/api"]
    # the same installation registered again is the same row, not a second one
    again = cl.post("/v1/github/installations", json={"installation_id": "111"}, headers=h)
    assert again.json()["id"] == cid
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM github_connections")).scalar_one() == 1


def test_other_accounts_cannot_see_or_read_an_installation(stubbed):
    _, stub, as_account = stubbed
    a, ha = as_account("a")
    b, hb = as_account("b")
    cid = a.post("/v1/github/installations", json={"installation_id": "111"}, headers=ha).json()["id"]
    assert b.get("/v1/github/installations").json()["items"] == []
    assert b.get(f"/v1/github/installations/{cid}/repositories").status_code == 404
    assert ("list_repositories", "111") not in stub.calls


def test_a_write_permission_is_refused_and_nothing_is_stored(stubbed):
    eng, stub, as_account = stubbed
    stub.permissions = {"contents": "write", "metadata": "read"}
    cl, h = as_account("a")
    r = cl.post("/v1/github/installations", json={"installation_id": "111"}, headers=h)
    assert r.status_code == 422 and r.json()["code"] == "github_permissions_not_read_only"
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM github_connections")).scalar_one() == 0


def test_an_installation_that_reports_no_permissions_is_refused(stubbed):
    """No permissions is not read-only. `all()` over an empty set is true, so this used to register a connection whose
    grants nobody had read; the check now fails closed and nothing is stored."""
    eng, stub, as_account = stubbed
    stub.permissions = {}
    cl, h = as_account("a")
    r = cl.post("/v1/github/installations", json={"installation_id": "111"}, headers=h)
    assert r.status_code == 422 and r.json()["code"] == "github_permissions_not_read_only"
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM github_connections")).scalar_one() == 0


COMMIT = "0123456789abcdef0123456789abcdef01234567"


def test_available_installations_lists_only_what_this_account_may_connect(stubbed):
    """Discovery replaces typing a numeric id. An installation another account already holds is not listed at all:
    held-by-someone-else and does-not-exist have to look the same, or one account can read the others off this route
    (ERR-04)."""
    eng, stub, as_account = stubbed
    a, ha = as_account("a")
    assert a.post("/v1/github/installations", json={"installation_id": "111"}, headers=ha).status_code == 201
    b, hb = as_account("b")
    listed = b.get("/v1/github/available-installations")
    assert listed.status_code == 200, listed.text
    items = {i["installation_id"]: i for i in listed.json()["items"]}
    # Another account's installation is absent, not present and marked: the difference is the whole fix.
    assert set(items) == {"222"}
    assert items["222"]["registered"] is False and items["222"]["read_only"] is True
    # The other account's installation appears nowhere in the body, in any field. Its login is not asserted on: the
    # stub reports both installations on one GitHub account, so that login legitimately names the installation this
    # caller may connect.
    assert "111" not in listed.text
    assert set(items["222"]) == {"installation_id", "account_login", "account_type", "permissions", "suspended",
                                 "registered", "read_only"}
    # The caller's own installation stays listed, marked registered.
    mine = {i["installation_id"]: i for i in a.get("/v1/github/available-installations").json()["items"]}
    assert mine["111"]["registered"] is True and set(mine) == {"111", "222"}


def test_refs_lists_the_branches_and_tags_of_a_granted_repository(stubbed):
    eng, stub, as_account = stubbed
    stub.refs = {"acme/web": RefListing(("main", "dev"), ("v1.0.0",))}
    cl, h = as_account("a")
    cid = cl.post("/v1/github/installations", json={"installation_id": "111"}, headers=h).json()["id"]
    listed = cl.get(f"/v1/github/installations/{cid}/repositories/acme/web/refs")
    assert listed.status_code == 200, listed.text
    assert listed.json() == {"repository": "acme/web", "branches": ["main", "dev"], "tags": ["v1.0.0"]}


def test_resolve_gives_the_immutable_commit_before_anything_is_imported(stubbed):
    """What the screen shows before Start: the commit a ref names now, with no archive fetched and no artifact written."""
    eng, stub, as_account = stubbed
    stub.commits = {("acme/web", "main"): COMMIT}
    stub.commit_dates = {("acme/web", "main"): "2026-12-04T07:21:38Z"}
    cl, h = as_account("a")
    cid = cl.post("/v1/github/installations", json={"installation_id": "111"}, headers=h).json()["id"]
    resolved = cl.get(f"/v1/github/installations/{cid}/repositories/acme/web/resolve", params={"ref": "main"})
    assert resolved.status_code == 200, resolved.text
    # The date travels with the hash: a person confirming "this is the point I am reviewing" needs something readable.
    assert resolved.json() == {"repository": "acme/web", "ref": "main", "commit": COMMIT,
                               "committed_at": "2026-12-04T07:21:38Z"}
    assert ("fetch_snapshot", "111:acme/web@main") not in stub.calls
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM artifact_versions")).scalar_one() == 0


def test_resolve_reports_no_date_when_github_sends_none(stubbed):
    """A payload without a committer or author date answers null, rather than a made-up date or a failed request."""
    eng, stub, as_account = stubbed
    stub.commits = {("acme/web", "main"): COMMIT}
    cl, h = as_account("a")
    cid = cl.post("/v1/github/installations", json={"installation_id": "111"}, headers=h).json()["id"]
    resolved = cl.get(f"/v1/github/installations/{cid}/repositories/acme/web/resolve", params={"ref": "main"})
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["commit"] == COMMIT and resolved.json()["committed_at"] is None


def test_resolve_of_a_ref_that_does_not_exist_is_a_422(stubbed):
    eng, stub, as_account = stubbed
    stub.commits = {("acme/web", "main"): COMMIT}
    cl, h = as_account("a")
    cid = cl.post("/v1/github/installations", json={"installation_id": "111"}, headers=h).json()["id"]
    missing = cl.get(f"/v1/github/installations/{cid}/repositories/acme/web/resolve",
                     params={"ref": "no-such-branch"})
    assert missing.status_code == 422 and missing.json()["code"] == "github_ref_not_found"


def test_refs_of_a_repository_the_installation_was_not_granted_is_a_422(stubbed):
    eng, stub, as_account = stubbed
    cl, h = as_account("a")
    cid = cl.post("/v1/github/installations", json={"installation_id": "111"}, headers=h).json()["id"]
    other = cl.get(f"/v1/github/installations/{cid}/repositories/acme/private/refs")
    assert other.status_code == 422 and other.json()["code"] == "github_repository_not_granted"


def test_an_installation_github_denies_is_not_registered(stubbed):
    eng, stub, as_account = stubbed
    cl, h = as_account("a")
    assert cl.post("/v1/github/installations", json={"installation_id": "999"}, headers=h).json()["code"] == "github_access_revoked"
    for bad in ("abc", "", "1" * 21):
        assert cl.post("/v1/github/installations", json={"installation_id": bad}, headers=h).status_code == 422
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM github_connections")).scalar_one() == 0


def test_access_revoked_after_registering_is_recorded_and_not_asked_again(stubbed):
    eng, stub, as_account = stubbed
    cl, h = as_account("a")
    cid = cl.post("/v1/github/installations", json={"installation_id": "111"}, headers=h).json()["id"]
    stub.revoked.add("111")
    r = cl.get(f"/v1/github/installations/{cid}/repositories")
    assert r.status_code == 409 and r.json()["code"] == "github_access_revoked"
    with eng.connect() as c:  # the error answer still left the revoked state committed
        assert c.execute(text("SELECT state FROM github_connections")).scalar_one() == "revoked"
    calls = len(stub.calls)
    assert cl.get(f"/v1/github/installations/{cid}/repositories").status_code == 409
    assert len(stub.calls) == calls  # the second read did not go to GitHub
    assert cl.get("/v1/github/installations").json()["items"][0]["state"] == "revoked"
    stub.revoked.clear()  # access returns: registering again makes it active
    assert cl.post("/v1/github/installations", json={"installation_id": "111"}, headers=h).json()["state"] == "active"
    assert cl.get(f"/v1/github/installations/{cid}/repositories").status_code == 200


def test_idempotency_key_is_required_and_replays(stubbed):
    _, stub, as_account = stubbed
    cl, h = as_account("a")
    short = {**h, "Idempotency-Key": "k" * 7}
    assert cl.post("/v1/github/installations", json={"installation_id": "111"}, headers=short).status_code == 422
    first = cl.post("/v1/github/installations", json={"installation_id": "111"}, headers={**h, "Idempotency-Key": "same-key-1"})
    n = len(stub.calls)
    second = cl.post("/v1/github/installations", json={"installation_id": "111"}, headers={**h, "Idempotency-Key": "same-key-1"})
    assert first.json() == second.json() and second.headers["Idempotency-Replayed"] == "true" and len(stub.calls) == n
    clash = cl.post("/v1/github/installations", json={"installation_id": "222"}, headers={**h, "Idempotency-Key": "same-key-1"})
    assert clash.status_code == 409


def test_without_an_app_configured_the_routes_answer_unavailable(env):  # noqa: F811
    _, _, login = env
    cl, h = login("a")
    r = cl.post("/v1/github/installations", json={"installation_id": "111"}, headers=h)
    assert r.status_code == 503


def test_settings_require_the_key_reference_only_when_intake_is_on():
    assert Settings(session_secret=SecretStr(SECRET)).require_github_key_ref() == ""
    with pytest.raises(RuntimeError):
        Settings(session_secret=SecretStr(SECRET), github_app_id="6054458").require_github_key_ref()
    assert Settings(github_app_id="1", github_app_key_ref="secret://x").require_github_key_ref() == "secret://x"


# --- the real client, against a fake transport ------------------------------------------------------

@pytest.fixture(scope="module")
def pem():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                  serialization.NoEncryption()).decode()


def _b64d(part: str) -> bytes:
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def test_app_jwt_is_a_valid_rs256_token_for_the_app(pem):
    key, text_pem = pem
    token = app_jwt("6054458", text_pem, now=1_000_000)
    head, claims, sig = token.split(".")
    key.public_key().verify(_b64d(sig), f"{head}.{claims}".encode(), padding.PKCS1v15(), hashes.SHA256())
    body = json.loads(_b64d(claims))
    assert body["iss"] == "6054458" and body["exp"] - body["iat"] <= 600


def test_a_key_stored_on_one_line_gets_its_line_breaks_back(pem):
    _, text_pem = pem
    one_line = " ".join(text_pem.strip().splitlines())
    assert normalise_pem(one_line) == text_pem
    assert normalise_pem(text_pem.strip().replace("\n", "\\n")) == text_pem
    token = app_jwt("1", normalise_pem(one_line), now=1)
    assert token.count(".") == 2


def _client(pem, handler):
    return HttpGitHubClient("6054458", pem[1], transport=httpx.MockTransport(handler))


def test_http_client_asks_for_read_only_tokens_and_pages_repositories(pem):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path))
        if request.url.path == "/app/installations/111":
            return httpx.Response(200, json={"permissions": {"contents": "read", "metadata": "read"}, "suspended_at": None})
        if request.url.path == "/app/installations/111/access_tokens":
            assert json.loads(request.content)["permissions"] == {"contents": "read", "metadata": "read"}
            return httpx.Response(201, json={"token": "ghs_x"})
        assert request.headers["authorization"] == "Bearer ghs_x"
        page = int(request.url.params["page"])
        n = 100 if page == 1 else 3
        return httpx.Response(200, json={"repositories": [
            {"id": page * 1000 + i, "full_name": f"o/r{page}-{i}", "private": True, "default_branch": "main"} for i in range(n)]})

    client = _client(pem, handler)
    assert client.get_installation("111").permissions == {"contents": "read", "metadata": "read"}
    assert len(client.list_repositories("111")) == 103
    assert all(method in {"GET", "POST"} for method, _ in seen) and seen[-1][1] == "/installation/repositories"


@pytest.mark.parametrize("status", [401, 403, 404])
def test_http_client_reads_these_statuses_as_revoked(pem, status):
    with pytest.raises(AccessRevoked):
        _client(pem, lambda r: httpx.Response(status)).get_installation("111")


def test_http_client_reads_a_suspended_installation_and_server_errors(pem):
    sus = _client(pem, lambda r: httpx.Response(200, json={"permissions": {"contents": "read"}, "suspended_at": "2026-12-01T00:00:00Z"}))
    assert sus.get_installation("111").suspended is True
    with pytest.raises(GitHubUnavailable):
        _client(pem, lambda r: httpx.Response(500)).get_installation("111")

    def boom(request):
        raise httpx.ConnectError("x")
    with pytest.raises(GitHubUnavailable):
        _client(pem, boom).get_installation("111")
