"""ERR-07: an installation on an organisation connects like any other the user can reach.

The install flow used to accept an installation only when GitHub said its account was a person and that person was the
caller, so an installation on an organisation never matched and the browser was told it had no personal installation.
The proof is now the list GitHub returns for the authenticated user, which already contains the organisations they can
reach, and the id to look for travels in the flow's own state because GitHub sends it on the install callback and not on
the OAuth one.
"""

from __future__ import annotations

import httpx
import pytest
from pydantic import SecretStr

from tracex.core.settings import Settings
from tracex.modules.github_intake import flow, oauth
from tracex.modules.github_intake.client import GitHubUnavailable

TOKEN = "gho_" + "a" * 36
PERSONAL = {"id": 99, "account": {"type": "User", "id": 7}}
ORGANISATION = {"id": 5, "account": {"type": "Organization", "id": 42, "login": "acme"}}


def _settings() -> Settings:
    return Settings(session_secret=SecretStr("z" * 40), allowed_origins=["https://localhost"],
                    github_app_client_id="Iv1.client", github_app_client_secret=SecretStr("client-secret"))


def _run(monkeypatch, installations, user_status: int = 200) -> list[str]:
    """Stub GitHub: the token exchange, the user, and the installations the user can reach. No live App."""
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path == "/login/oauth/access_token":
            return httpx.Response(200, json={"access_token": TOKEN})
        if request.url.path == "/user":
            return httpx.Response(user_status, json={"id": 7})
        if request.url.path == "/user/installations":
            return httpx.Response(200, json={"installations": installations})
        return httpx.Response(204)

    real = httpx.Client
    monkeypatch.setattr(oauth.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    return paths


def call(wanted: str | None) -> str | None:
    return oauth.personal_installation(_settings(), "https://localhost/cb", "code", "state", b"k", wanted=wanted)


def test_an_organisation_installation_the_user_can_reach_is_accepted(monkeypatch):  # noqa: ANN001
    _run(monkeypatch, [PERSONAL, ORGANISATION])
    assert call("5") == "5"


def test_an_installation_id_the_user_cannot_reach_is_refused(monkeypatch):  # noqa: ANN001
    _run(monkeypatch, [PERSONAL, ORGANISATION])
    assert call("12345") is None


def test_with_no_id_in_the_state_the_callers_own_personal_installation_is_used(monkeypatch):  # noqa: ANN001
    _run(monkeypatch, [PERSONAL, ORGANISATION])
    assert call(None) == "99"


def test_with_no_id_in_the_state_an_organisation_only_list_answers_none(monkeypatch):  # noqa: ANN001
    """Absent means the person did not arrive through an installation link: nothing is chosen for them."""
    _run(monkeypatch, [ORGANISATION])
    assert call(None) is None


def test_a_lookup_that_fails_is_an_unavailable_not_a_missing_installation(monkeypatch):  # noqa: ANN001
    _run(monkeypatch, [], user_status=500)
    with pytest.raises(GitHubUnavailable):
        call(None)


def test_the_installation_id_travels_in_the_state_the_flow_issued() -> None:
    assert flow.installation_from_state("finish.5." + "a" * 32) == "5"
    assert flow.installation_from_state("finish." + "a" * 32) is None
    assert flow.installation_from_state("authorize." + "a" * 32) is None
