"""Verify the personal installation using a short-lived GitHub user token."""

import base64
import contextlib
import hashlib
import hmac
from urllib.parse import urlencode

import httpx

from tracex.core.settings import Settings
from tracex.modules.github_intake.client import GitHubUnavailable

AUTHORIZE = "https://github.com/login/oauth/authorize"


def verifier(secret: bytes, state: str) -> str:
    return hmac.new(secret, state.encode(), hashlib.sha256).hexdigest()


def authorization_url(settings: Settings, callback: str, state: str, secret: bytes) -> str:
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier(secret, state).encode()).digest()).decode().rstrip("=")
    return AUTHORIZE + "?" + urlencode({
        "client_id": settings.github_app_client_id, "redirect_uri": callback, "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256",
    })


def _revoke(client: httpx.Client, settings: Settings, token: str) -> None:
    """Ask GitHub to drop the user token as soon as the lookup is done. Best effort: a failure here changes nothing the
    caller was told, and the token expires on GitHub's own clock either way."""
    with contextlib.suppress(httpx.HTTPError):
        client.request("DELETE", f"https://api.github.com/applications/{settings.github_app_client_id}/token",
                       auth=(settings.github_app_client_id, settings.github_app_client_secret.get_secret_value()),
                       headers={"Accept": "application/vnd.github+json"}, json={"access_token": token})


def personal_installation(settings: Settings, callback: str, code: str, state: str, secret: bytes,
                          wanted: str | None = None) -> str | None:
    """The installation this user may connect, proved by the installations GitHub says the user can reach.

    ``wanted`` is the installation id this flow carried in its own state. It is accepted when it appears in
    ``/user/installations``, which lists what the authenticated user can reach, organisations included: whether the
    account behind an installation is a person or an organisation is not the test, and treating it as one left every
    organisation installation with no way to connect (ERR-07). With no id to check, the answer is the caller's own
    personal installation, which is what the authorize leg can derive on its own.
    """
    try:
        with httpx.Client(timeout=settings.github_timeout_seconds) as client:
            exchange = client.post("https://github.com/login/oauth/access_token", headers={"Accept": "application/json"},
                                   data={"client_id": settings.github_app_client_id,
                                         "client_secret": settings.github_app_client_secret.get_secret_value(),
                                         "code": code, "redirect_uri": callback, "code_verifier": verifier(secret, state)})
            exchange.raise_for_status()
            token = exchange.json()["access_token"]
            try:
                headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
                user_id = None
                if wanted is None:
                    user = client.get("https://api.github.com/user", headers=headers)
                    user.raise_for_status()
                    user_id = user.json()["id"]
                for page in range(1, 11):
                    response = client.get("https://api.github.com/user/installations", headers=headers,
                                          params={"per_page": 100, "page": page})
                    response.raise_for_status()
                    installations = response.json()["installations"]
                    for installation in installations:
                        if wanted is not None:
                            if str(installation["id"]) == wanted:
                                return wanted
                            continue
                        account = installation.get("account") or {}
                        if account.get("type") == "User" and account.get("id") == user_id:
                            return str(installation["id"])
                    if len(installations) < 100:
                        break
            finally:
                _revoke(client, settings, token)
    except (httpx.HTTPError, KeyError, TypeError, ValueError, AttributeError):
        raise GitHubUnavailable() from None
    return None
