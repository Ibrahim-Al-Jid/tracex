"""The GitHub App read-only seam.

Everything TraceX asks of GitHub in R1 goes through ``GitHubClient``: read an installation, list the repositories it was
granted. The seam has two implementations. ``StubGitHubClient`` is offline and deterministic and is what every test
uses. ``HttpGitHubClient`` talks to the GitHub REST API with the App's private key; it has not been run against GitHub
from this repository (see docs/foundation/github-intake.md for what was and was not verified).

Access that GitHub has taken back (a 401 or 403, a 404 on the installation, or a suspended installation) is raised as
``AccessRevoked`` so the caller can record the connection as revoked. Anything else that goes wrong is
``GitHubUnavailable``. Neither carries a token, a key or a response body.
"""

from __future__ import annotations

import base64
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

API = "https://api.github.com"
#: What the App is registered for. R1 reads repository contents and metadata and writes nothing.
READ_ONLY_PERMISSIONS = {"contents": "read", "metadata": "read"}


class AccessRevoked(Exception):
    """GitHub no longer lets this installation be read."""


class GitHubUnavailable(Exception):
    """GitHub could not be reached or answered something unusable."""


@dataclass(frozen=True)
class Installation:
    installation_id: str
    permissions: dict[str, str]
    suspended: bool = False


@dataclass(frozen=True)
class Repository:
    repository_id: int
    full_name: str
    private: bool
    default_branch: str


class GitHubClient(Protocol):
    def get_installation(self, installation_id: str) -> Installation: ...
    def list_repositories(self, installation_id: str) -> list[Repository]: ...


class StubGitHubClient:
    """Offline stand-in. ``installations`` maps an installation id to its repositories; ``revoked`` ids raise."""

    def __init__(self, installations: dict[str, list[Repository]] | None = None, revoked: set[str] | None = None,
                 permissions: dict[str, str] | None = None) -> None:
        self.installations = installations or {}
        self.revoked = revoked if revoked is not None else set()
        self.permissions = permissions or dict(READ_ONLY_PERMISSIONS)
        self.calls: list[tuple[str, str]] = []

    def get_installation(self, installation_id: str) -> Installation:
        self.calls.append(("get_installation", installation_id))
        if installation_id in self.revoked:
            raise AccessRevoked()
        if installation_id not in self.installations:
            raise AccessRevoked()
        return Installation(installation_id, dict(self.permissions))

    def list_repositories(self, installation_id: str) -> list[Repository]:
        self.calls.append(("list_repositories", installation_id))
        if installation_id in self.revoked or installation_id not in self.installations:
            raise AccessRevoked()
        return list(self.installations[installation_id])


def _b64(data: bytes) -> bytes:
    return base64.urlsafe_b64encode(data).rstrip(b"=")


def app_jwt(app_id: str, private_key_pem: str, now: float | None = None) -> str:
    """The short-lived RS256 token that proves we are the App. Ten minutes is GitHub's ceiling; nine is used."""
    issued = int(now if now is not None else time.time())
    header = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode())
    claims = _b64(json.dumps({"iat": issued - 30, "exp": issued + 9 * 60, "iss": app_id}, separators=(",", ":")).encode())
    key = serialization.load_pem_private_key(private_key_pem.encode(), password=None)
    if not isinstance(key, rsa.RSAPrivateKey):
        raise ValueError("the App key must be an RSA key")
    signature = key.sign(header + b"." + claims, padding.PKCS1v15(), hashes.SHA256())
    return (header + b"." + claims + b"." + _b64(signature)).decode()


def normalise_pem(value: str) -> str:
    """A key kept on one line (line breaks replaced by spaces or literal \\n) is put back into PEM lines."""
    text = value.strip().replace("\\n", "\n")
    if "\n" in text:
        return text + "\n"
    for kind in ("RSA PRIVATE KEY", "PRIVATE KEY"):
        begin, end = f"-----BEGIN {kind}-----", f"-----END {kind}-----"
        if text.startswith(begin) and text.endswith(end):
            body = text[len(begin):-len(end)].replace(" ", "")
            lines = [body[i:i + 64] for i in range(0, len(body), 64)]
            return "\n".join([begin, *lines, end]) + "\n"
    return text + "\n"


class HttpGitHubClient:
    def __init__(self, app_id: str, private_key_pem: str, *, timeout: float = 10, base_url: str = API,
                 transport: httpx.BaseTransport | None = None) -> None:
        self._app_id = app_id
        self._pem = normalise_pem(private_key_pem)
        self._http = httpx.Client(base_url=base_url, timeout=timeout, transport=transport, headers={
            "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})

    def _send(self, method: str, path: str, token: str, **kwargs: object) -> httpx.Response:
        try:
            response = self._http.request(method, path, headers={"Authorization": f"Bearer {token}"}, **kwargs)  # type: ignore[arg-type]
        except httpx.HTTPError:
            raise GitHubUnavailable() from None
        if response.status_code in (401, 403, 404):
            raise AccessRevoked()
        if response.status_code >= 400:
            raise GitHubUnavailable()
        return response

    def _jwt(self) -> str:
        try:
            return app_jwt(self._app_id, self._pem)
        except (ValueError, TypeError):
            raise GitHubUnavailable() from None

    def get_installation(self, installation_id: str) -> Installation:
        body = self._send("GET", f"/app/installations/{installation_id}", self._jwt()).json()
        return Installation(installation_id, {str(k): str(v) for k, v in body.get("permissions", {}).items()},
                            suspended=body.get("suspended_at") is not None)

    def _installation_token(self, installation_id: str) -> str:
        body = self._send("POST", f"/app/installations/{installation_id}/access_tokens", self._jwt(),
                          json={"permissions": READ_ONLY_PERMISSIONS}).json()
        return str(body["token"])

    def list_repositories(self, installation_id: str) -> list[Repository]:
        token = self._installation_token(installation_id)
        found: list[Repository] = []
        page = 1
        while page <= 10:
            body = self._send("GET", "/installation/repositories", token, params={"per_page": 100, "page": page}).json()
            for r in body.get("repositories", []):
                found.append(Repository(int(r["id"]), str(r["full_name"]), bool(r["private"]), str(r["default_branch"])))
            if len(body.get("repositories", [])) < 100:
                break
            page += 1
        return found


class DisabledGitHubClient:
    """Used when no App is configured: every call says GitHub is unavailable, which the API answers as 503."""

    def get_installation(self, installation_id: str) -> Installation:
        raise GitHubUnavailable()

    def list_repositories(self, installation_id: str) -> list[Repository]:
        raise GitHubUnavailable()


class LazyKeyGitHubClient:
    """Reads the App key from the secret store on first use, so a missing key fails a request, not startup of other routes."""

    def __init__(self, app_id: str, read_key: Callable[[], str], timeout: float) -> None:
        self._app_id, self._read_key, self._timeout = app_id, read_key, timeout
        self._client: HttpGitHubClient | None = None

    def _real(self) -> HttpGitHubClient:
        if self._client is None:
            try:
                key = self._read_key()
            except Exception:
                raise GitHubUnavailable() from None
            self._client = HttpGitHubClient(self._app_id, key, timeout=self._timeout)
        return self._client

    def get_installation(self, installation_id: str) -> Installation:
        return self._real().get_installation(installation_id)

    def list_repositories(self, installation_id: str) -> list[Repository]:
        return self._real().list_repositories(installation_id)
