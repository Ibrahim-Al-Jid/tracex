"""The installation token stays on GitHub's own origin, and the archive download stays bounded.

GitHub answers a zipball request with a redirect to ``codeload.github.com``, which is a different origin, so the token
that authorised the request must not travel with it. httpx drops the header itself when a redirect leaves the origin;
this pins that behaviour on the path that carries the one credential, because a test of the happy path alone would not
notice the token being carried along, and it pins the size bound on the same stream.
"""

from __future__ import annotations

import httpx
import pytest

from tracex.modules.github_intake.client import ArchiveTooLarge, HttpGitHubClient

TOKEN = "ghs_syntheticinstallationtoken0000000000000000"
COMMIT = "a" * 40
ARCHIVE = b"PK\x03\x04synthetic-archive"


def _client(handler, max_bytes: int = 1024) -> HttpGitHubClient:
    client = HttpGitHubClient("1234", "unused-in-this-test", transport=httpx.MockTransport(handler),
                              base_url="https://api.github.com")
    client._jwt = lambda: "synthetic-jwt"  # noqa: SLF001 - the key never enters this test
    return client


def _recording(seen: list[tuple[str, str, str | None]], *, redirect_to: str | None, body: bytes):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url), request.headers.get("authorization")))
        if request.method == "POST" and request.url.path.endswith("/access_tokens"):
            return httpx.Response(201, json={"token": TOKEN})
        if request.url.path.startswith("/repos/") and "/commits/" in request.url.path:
            return httpx.Response(200, json={"sha": COMMIT})
        if request.url.path.startswith("/repos/") and "/zipball/" in request.url.path and redirect_to:
            return httpx.Response(302, headers={"Location": redirect_to})
        return httpx.Response(200, content=body)
    return handler


def test_the_installation_token_does_not_follow_a_redirect_to_another_origin() -> None:
    seen: list[tuple[str, str, str | None]] = []
    client = _client(_recording(seen, redirect_to="https://codeload.github.com/o/r/zip/" + COMMIT, body=ARCHIVE))

    archive = client.fetch_snapshot("1", "o/r", "main", max_bytes=1024)

    assert archive.data == ARCHIVE
    assert archive.commit == COMMIT
    zipball = next(entry for entry in seen if "/zipball/" in entry[1])
    codeload = next(entry for entry in seen if entry[1].startswith("https://codeload.github.com/"))
    assert zipball[2] == f"Bearer {TOKEN}", "the archive request is authorised"
    assert codeload[2] is None, "the token must not travel to another origin"


def test_an_archive_past_the_bound_is_refused_and_keeps_nothing() -> None:
    seen: list[tuple[str, str, str | None]] = []
    client = _client(_recording(seen, redirect_to=None, body=b"x" * 4096), max_bytes=1024)

    with pytest.raises(ArchiveTooLarge):
        client.fetch_snapshot("1", "o/r", "main", max_bytes=1024)
