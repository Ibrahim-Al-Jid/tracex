"""The GitHub App read-only seam.

Everything TraceX asks of GitHub in R1 goes through ``GitHubClient``: read an installation, list the repositories it was
granted. The seam has two implementations. ``StubGitHubClient`` is offline and deterministic and is what every test
uses. ``HttpGitHubClient`` talks to the GitHub REST API with the App's private key; it has not been run against GitHub
from this repository (see docs/foundation/github-intake.md for what was and was not verified).

Access that GitHub has taken back (a 401, a 404 on the installation, or a suspended installation) is raised as
``AccessRevoked`` so the caller can record the connection as revoked. A 403 is read before it is believed: GitHub
answers a rate limit with 403 too, and revoking an installation over an hour-long rate limit threw away access that
comes back by itself. Anything else that goes wrong is ``GitHubUnavailable``. Neither carries a token, a key or a response body.
"""

from __future__ import annotations

import base64
import json
import time
import urllib.parse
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


class RepositoryNotGranted(Exception):
    """The installation was not granted this repository."""


class RefNotFound(Exception):
    """The branch, tag or commit does not exist in the repository."""


class ArchiveTooLarge(Exception):
    """The repository archive is over the compressed size limit. Nothing past the limit was kept."""


class GitHubUnavailable(Exception):
    """GitHub could not be reached or answered something unusable."""


@dataclass(frozen=True)
class Installation:
    installation_id: str
    permissions: dict[str, str]
    suspended: bool = False
    #: The GitHub account the installation belongs to, and whether it is a User or an Organization. A picker that shows
    #: only numeric installation ids is a list nobody can choose from, so both travel with the installation.
    account_login: str | None = None
    account_type: str | None = None


@dataclass(frozen=True)
class Repository:
    repository_id: int
    full_name: str
    private: bool
    default_branch: str


@dataclass(frozen=True)
class ResolvedCommit:
    """One commit, and when it was committed.

    The date travels with the hash because a screen that asks a person to confirm "this is the point I am reviewing" has
    to show something a person can read: a bare 40-character hash names nothing. It is the committer date GitHub reports,
    in GitHub's own ISO-8601 form, and it is None when the answer does not carry one.
    """

    commit: str
    committed_at: str | None = None


@dataclass(frozen=True)
class RefListing:
    """The branch and tag names GitHub reports for one repository, as they are, so a screen can offer them."""

    branches: tuple[str, ...]
    tags: tuple[str, ...]


@dataclass(frozen=True)
class PinnedArchive:
    """A repository at one commit: the 40-character commit id the ref resolved to, and the archive of that commit."""

    commit: str
    data: bytes


def _access_revoked(response: httpx.Response) -> bool:
    """Whether GitHub's answer means the access is gone, rather than "you are going too fast".

    GitHub answers a rate limit with 403, so reading every 403 as a revocation disconnected an installation for the hour
    a rate limit lasts, and a 403 is also what the older abuse rules answer. The headers say which it is:
    ``x-ratelimit-remaining: 0`` or a ``Retry-After`` is a rate limit, and when neither is there the body's own message
    is read for the same thing. Abuse detection says neither "rate limit" nor sends a ``Retry-After`` ("You have
    triggered an abuse detection mechanism"), and it is the same wait-and-try-again answer, so it is read from the
    message too. A 401 and a 404 stay revoked: neither is something waiting fixes.
    """
    if response.status_code in (401, 404):
        return True
    if response.status_code != 403:
        return False
    if response.headers.get("x-ratelimit-remaining") == "0" or response.headers.get("retry-after"):
        return False
    try:
        body = response.json()
    except (ValueError, httpx.HTTPError):
        body = None
    message = str(body.get("message", "")) if isinstance(body, dict) else ""
    lowered = message.lower()
    return "rate limit" not in lowered and "abuse" not in lowered


class GitHubClient(Protocol):
    def get_installation(self, installation_id: str) -> Installation: ...
    def list_installations(self) -> list[Installation]: ...
    def list_repositories(self, installation_id: str) -> list[Repository]: ...
    def list_refs(self, installation_id: str, full_name: str) -> RefListing: ...
    def resolve_ref(self, installation_id: str, full_name: str, ref: str) -> ResolvedCommit: ...
    def fetch_snapshot(self, installation_id: str, full_name: str, ref: str, max_bytes: int) -> PinnedArchive: ...


class StubGitHubClient:
    """Offline stand-in. ``installations`` maps an installation id to its repositories; ``revoked`` ids raise."""

    def __init__(self, installations: dict[str, list[Repository]] | None = None, revoked: set[str] | None = None,
                 permissions: dict[str, str] | None = None,
                 commits: dict[tuple[str, str], str] | None = None,
                 archives: dict[tuple[str, str], bytes] | None = None,
                 refs: dict[str, RefListing] | None = None,
                 account: tuple[str, str] | None = None,
                 commit_dates: dict[tuple[str, str], str] | None = None) -> None:
        self.commits = commits or {}
        self.archives = archives or {}
        self.refs = refs or {}
        self.account = account
        self.commit_dates = commit_dates or {}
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

    def list_installations(self) -> list[Installation]:
        self.calls.append(("list_installations", ""))
        login, kind = self.account if self.account is not None else (None, None)
        return [Installation(i, dict(self.permissions), account_login=login, account_type=kind)
                for i in sorted(self.installations) if i not in self.revoked]

    def list_refs(self, installation_id: str, full_name: str) -> RefListing:
        self.calls.append(("list_refs", f"{installation_id}:{full_name}"))
        if installation_id in self.revoked or installation_id not in self.installations:
            raise AccessRevoked()
        if full_name not in {r.full_name for r in self.installations[installation_id]}:
            raise RepositoryNotGranted()
        if full_name in self.refs:
            return self.refs[full_name]
        # No listing configured: the refs the stub can resolve are the refs it reports, so a test that only cares
        # about resolution does not have to state them twice.
        return RefListing(tuple(sorted({ref for (name, ref) in self.commits if name == full_name})), ())

    def resolve_ref(self, installation_id: str, full_name: str, ref: str) -> ResolvedCommit:
        self.calls.append(("resolve_ref", f"{installation_id}:{full_name}@{ref}"))
        if installation_id in self.revoked or installation_id not in self.installations:
            raise AccessRevoked()
        if full_name not in {r.full_name for r in self.installations[installation_id]}:
            raise RepositoryNotGranted()
        commit = self.commits.get((full_name, ref))
        if commit is None:
            raise RefNotFound()
        return ResolvedCommit(commit, self.commit_dates.get((full_name, ref)))

    def list_repositories(self, installation_id: str) -> list[Repository]:
        self.calls.append(("list_repositories", installation_id))
        if installation_id in self.revoked or installation_id not in self.installations:
            raise AccessRevoked()
        return list(self.installations[installation_id])

    def fetch_snapshot(self, installation_id: str, full_name: str, ref: str, max_bytes: int) -> PinnedArchive:
        self.calls.append(("fetch_snapshot", f"{installation_id}:{full_name}@{ref}"))
        if installation_id in self.revoked or installation_id not in self.installations:
            raise AccessRevoked()
        if full_name not in {r.full_name for r in self.installations[installation_id]}:
            raise RepositoryNotGranted()
        commit = self.commits.get((full_name, ref))
        if commit is None:
            raise RefNotFound()
        data = self.archives[(full_name, commit)]
        if len(data) > max_bytes:
            raise ArchiveTooLarge()
        return PinnedArchive(commit, data)


def _owner_and_name(full_name: str) -> tuple[str, str]:
    """The two halves of ``owner/name``, refused unless each half is one path segment.

    ``fetch_snapshot`` keeps its own inline copy of this rule and is left exactly as it is: the import path is the one
    that has run against real GitHub, and the resolution calls added beside it must not change its behaviour.
    """
    owner, _, name = full_name.partition("/")
    if not owner or not name or "/" in name or ".." in (owner, name):
        raise RepositoryNotGranted()
    return owner, name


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
        if _access_revoked(response):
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

    def list_installations(self) -> list[Installation]:
        """Every installation of this App, across the accounts that installed it. App-level, so no user token."""
        found: list[Installation] = []
        token = self._jwt()
        page = 1
        while page <= 10:
            body = self._send("GET", "/app/installations", token, params={"per_page": 100, "page": page}).json()
            if not isinstance(body, list):
                raise GitHubUnavailable()
            for item in body:
                account = item.get("account") or {}
                found.append(Installation(str(item["id"]),
                                          {str(k): str(v) for k, v in item.get("permissions", {}).items()},
                                          suspended=item.get("suspended_at") is not None,
                                          account_login=account.get("login"), account_type=account.get("type")))
            if len(body) < 100:
                break
            page += 1
        return found

    def _repo_token(self, installation_id: str, name: str) -> str:
        """An installation token limited to one repository and to contents and metadata read.

        Kept separate from ``fetch_snapshot``'s own inline request on purpose: that path has run against real GitHub and
        is left untouched. This is the same request, for the calls that only read names and a commit id.
        """
        try:
            response = self._http.request(
                "POST", f"/app/installations/{installation_id}/access_tokens",
                headers={"Authorization": f"Bearer {self._jwt()}"},
                json={"permissions": READ_ONLY_PERMISSIONS, "repositories": [name]})
        except httpx.HTTPError:
            raise GitHubUnavailable() from None
        if response.status_code == 422:
            raise RepositoryNotGranted()
        if _access_revoked(response):
            raise AccessRevoked()
        if response.status_code >= 400:
            raise GitHubUnavailable()
        return str(response.json()["token"])

    def _names(self, path: str, token: str) -> list[str]:
        names: list[str] = []
        page = 1
        while page <= 10:
            body = self._send("GET", path, token, params={"per_page": 100, "page": page}).json()
            if not isinstance(body, list):
                raise GitHubUnavailable()
            names.extend(str(item["name"]) for item in body)
            if len(body) < 100:
                break
            page += 1
        return names

    def list_refs(self, installation_id: str, full_name: str) -> RefListing:
        _, name = _owner_and_name(full_name)
        token = self._repo_token(installation_id, name)
        return RefListing(tuple(self._names(f"/repos/{full_name}/branches", token)),
                          tuple(self._names(f"/repos/{full_name}/tags", token)))

    def resolve_ref(self, installation_id: str, full_name: str, ref: str) -> ResolvedCommit:
        """The commit a branch, tag or commit id names right now, and when it was committed. Nothing is downloaded."""
        _, name = _owner_and_name(full_name)
        if not ref.strip() or ".." in ref.split("/"):
            raise RefNotFound()
        token = self._repo_token(installation_id, name)
        try:
            found = self._http.get(f"/repos/{full_name}/commits/{urllib.parse.quote(ref, safe='')}",
                                   headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError:
            raise GitHubUnavailable() from None
        if found.status_code in (404, 422):
            raise RefNotFound()
        if _access_revoked(found):
            raise AccessRevoked()
        if found.status_code >= 400:
            raise GitHubUnavailable()
        body = found.json()
        commit = str(body["sha"])
        if len(commit) != 40 or any(c not in "0123456789abcdef" for c in commit):
            raise GitHubUnavailable()
        # The committer date is the commit's own date; the author date can be much older after a rebase. Either may be
        # absent on an unusual payload, and an absent date is reported as absent rather than guessed.
        detail = body.get("commit") or {}
        committed_at = (detail.get("committer") or {}).get("date") or (detail.get("author") or {}).get("date")
        return ResolvedCommit(commit, committed_at if isinstance(committed_at, str) else None)

    def _installation_token(self, installation_id: str) -> str:
        body = self._send("POST", f"/app/installations/{installation_id}/access_tokens", self._jwt(),
                          json={"permissions": READ_ONLY_PERMISSIONS}).json()
        return str(body["token"])

    def fetch_snapshot(self, installation_id: str, full_name: str, ref: str, max_bytes: int) -> PinnedArchive:
        """Resolve ``ref`` to a commit and download that commit's archive, with a token limited to this one repository.

        No submodule is fetched (a GitHub archive carries none) and nothing is cloned. The download is read in chunks and
        stops, keeping nothing, as soon as it passes ``max_bytes``.
        """
        owner, _, name = full_name.partition("/")
        if not owner or not name or "/" in name or ".." in (owner, name):
            raise RepositoryNotGranted()
        # A ref is a name, never a path: a ".." segment in one would walk the request to another route, and the API's
        # own pattern for this parameter accepts "." and "/", so it is refused here rather than trusted.
        if not ref.strip() or ".." in ref.split("/"):
            raise RefNotFound()
        try:
            response = self._http.request(
                "POST", f"/app/installations/{installation_id}/access_tokens",
                headers={"Authorization": f"Bearer {self._jwt()}"},
                json={"permissions": READ_ONLY_PERMISSIONS, "repositories": [name]})
        except httpx.HTTPError:
            raise GitHubUnavailable() from None
        if response.status_code == 422:
            raise RepositoryNotGranted()
        if _access_revoked(response):
            raise AccessRevoked()
        if response.status_code >= 400:
            raise GitHubUnavailable()
        token = str(response.json()["token"])
        auth = {"Authorization": f"Bearer {token}"}
        try:
            found = self._http.get(f"/repos/{full_name}/commits/{urllib.parse.quote(ref, safe='')}", headers=auth)
        except httpx.HTTPError:
            raise GitHubUnavailable() from None
        if found.status_code in (404, 422):
            raise RefNotFound()
        if _access_revoked(found):
            raise AccessRevoked()
        if found.status_code >= 400:
            raise GitHubUnavailable()
        commit = str(found.json()["sha"])
        if len(commit) != 40 or any(c not in "0123456789abcdef" for c in commit):
            raise GitHubUnavailable()
        chunks: list[bytes] = []
        size = 0
        try:
            with self._http.stream("GET", f"/repos/{full_name}/zipball/{commit}", headers=auth,
                                   follow_redirects=True) as download:
                if download.status_code in (404, 422):
                    raise RefNotFound()
                if _access_revoked(download):
                    raise AccessRevoked()
                if download.status_code >= 400:
                    raise GitHubUnavailable()
                for chunk in download.iter_bytes(65536):
                    size += len(chunk)
                    if size > max_bytes:
                        raise ArchiveTooLarge()
                    chunks.append(chunk)
        except httpx.HTTPError:
            raise GitHubUnavailable() from None
        return PinnedArchive(commit, b"".join(chunks))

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

    def list_installations(self) -> list[Installation]:
        raise GitHubUnavailable()

    def list_refs(self, installation_id: str, full_name: str) -> RefListing:
        raise GitHubUnavailable()

    def resolve_ref(self, installation_id: str, full_name: str, ref: str) -> ResolvedCommit:
        raise GitHubUnavailable()

    def list_repositories(self, installation_id: str) -> list[Repository]:
        raise GitHubUnavailable()

    def fetch_snapshot(self, installation_id: str, full_name: str, ref: str, max_bytes: int) -> PinnedArchive:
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
            except Exception:  # the key is read on first use, so a read failure answers this request unavailable, not the process
                raise GitHubUnavailable() from None
            self._client = HttpGitHubClient(self._app_id, key, timeout=self._timeout)
        return self._client

    def get_installation(self, installation_id: str) -> Installation:
        return self._real().get_installation(installation_id)

    def list_installations(self) -> list[Installation]:
        return self._real().list_installations()

    def list_refs(self, installation_id: str, full_name: str) -> RefListing:
        return self._real().list_refs(installation_id, full_name)

    def resolve_ref(self, installation_id: str, full_name: str, ref: str) -> ResolvedCommit:
        return self._real().resolve_ref(installation_id, full_name, ref)

    def list_repositories(self, installation_id: str) -> list[Repository]:
        return self._real().list_repositories(installation_id)

    def fetch_snapshot(self, installation_id: str, full_name: str, ref: str, max_bytes: int) -> PinnedArchive:
        return self._real().fetch_snapshot(installation_id, full_name, ref, max_bytes)
