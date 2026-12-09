"""The user token the install flow asks GitHub for is revoked once the lookup is done, found or not, failed or not."""

from __future__ import annotations

import httpx
import pytest
from pydantic import SecretStr

from tracex.core.settings import Settings
from tracex.modules.github_intake import oauth
from tracex.modules.github_intake.client import GitHubUnavailable

TOKEN = "gho_" + "a" * 36


def _settings() -> Settings:
    return Settings(session_secret=SecretStr("z" * 40), allowed_origins=["https://localhost"],
                    github_app_client_id="Iv1.client", github_app_client_secret=SecretStr("client-secret"))


def _run(monkeypatch, handler):
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    real = httpx.Client
    monkeypatch.setattr(oauth.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(record), **kw))
    return seen


def _github(installations, user_status=200):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/login/oauth/access_token":
            return httpx.Response(200, json={"access_token": TOKEN})
        if path == "/user":
            return httpx.Response(user_status, json={"id": 7})
        if path == "/user/installations":
            return httpx.Response(200, json={"installations": installations})
        return httpx.Response(204)

    return handler


def _revocations(seen):
    return [r for r in seen if r.method == "DELETE"]


def test_the_token_is_revoked_after_a_match(monkeypatch):
    seen = _run(monkeypatch, _github([{"id": 99, "account": {"type": "User", "id": 7}}]))
    assert oauth.personal_installation(_settings(), "https://localhost/cb", "code", "state", b"k") == "99"
    revoked = _revocations(seen)
    assert len(revoked) == 1 and revoked[0].url.path == "/applications/Iv1.client/token"
    assert TOKEN.encode() in revoked[0].content and revoked[0].headers["authorization"].startswith("Basic ")


def test_the_token_is_revoked_when_nothing_matches(monkeypatch):
    seen = _run(monkeypatch, _github([{"id": 5, "account": {"type": "Organization", "id": 7}}]))
    assert oauth.personal_installation(_settings(), "https://localhost/cb", "code", "state", b"k") is None
    assert len(_revocations(seen)) == 1


def test_the_token_is_revoked_when_a_lookup_fails(monkeypatch):
    seen = _run(monkeypatch, _github([], user_status=500))
    with pytest.raises(GitHubUnavailable):
        oauth.personal_installation(_settings(), "https://localhost/cb", "code", "state", b"k")
    assert len(_revocations(seen)) == 1


def test_a_failed_revocation_changes_nothing_the_caller_sees(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            raise httpx.ConnectError("down")
        return _github([{"id": 99, "account": {"type": "User", "id": 7}}])(request)

    _run(monkeypatch, handler)
    assert oauth.personal_installation(_settings(), "https://localhost/cb", "code", "state", b"k") == "99"
