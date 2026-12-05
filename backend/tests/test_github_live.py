"""Credential-gated check against the real GitHub API (R1.6 Stage B).

Skipped unless all three variables are set. It only reads: it asks for a read-only installation token, lists the
repositories the installation grants and pulls one pinned archive through the same code path the product uses.

    TRACEX_LIVE_GITHUB_APP_ID=...  TRACEX_LIVE_GITHUB_KEY_FILE=/path/to/app.pem  TRACEX_LIVE_GITHUB_INSTALLATION_ID=...
    optional: TRACEX_LIVE_GITHUB_REPO=owner/name (default: the first granted repository)
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tracex.core.limits import load_limits
from tracex.modules.github_intake.archive import unwrap_and_normalise
from tracex.modules.github_intake.client import HttpGitHubClient, RefNotFound, normalise_pem

APP_ID = os.environ.get("TRACEX_LIVE_GITHUB_APP_ID", "")
KEY_FILE = os.environ.get("TRACEX_LIVE_GITHUB_KEY_FILE", "")
INSTALLATION = os.environ.get("TRACEX_LIVE_GITHUB_INSTALLATION_ID", "")

pytestmark = pytest.mark.skipif(not (APP_ID and KEY_FILE and INSTALLATION), reason="live GitHub credentials not set")


@pytest.fixture(scope="module")
def client() -> HttpGitHubClient:
    return HttpGitHubClient(APP_ID, normalise_pem(Path(KEY_FILE).read_text()))


def test_installation_is_read_only_and_active(client):
    installation = client.get_installation(INSTALLATION)
    assert not installation.suspended
    # The product refuses an installation unless every permission is read (`only_reads`), and this asserts the same
    # thing. It used to also pin the names to contents and metadata, which the live installation fails: it was
    # granted `actions: read` as well. That is read-only and the product accepts it.
    assert {"contents", "metadata"} <= set(installation.permissions)
    assert all(level == "read" for level in installation.permissions.values())


def test_a_pinned_snapshot_is_fetched_and_normalised(client):
    repos = client.list_repositories(INSTALLATION)
    assert repos
    wanted = os.environ.get("TRACEX_LIVE_GITHUB_REPO") or repos[0].full_name
    assert wanted in {r.full_name for r in repos}
    limits = load_limits()
    pinned = client.fetch_snapshot(INSTALLATION, wanted, "HEAD", limits.zip_max_compressed_bytes)
    assert len(pinned.commit) == 40
    first = unwrap_and_normalise(pinned.data, limits)
    assert first == unwrap_and_normalise(pinned.data, limits)


def test_a_missing_ref_is_reported_not_raised_as_a_server_error(client):
    repo = os.environ.get("TRACEX_LIVE_GITHUB_REPO") or client.list_repositories(INSTALLATION)[0].full_name
    with pytest.raises(RefNotFound):
        client.fetch_snapshot(INSTALLATION, repo, "no-such-ref-tracex-live-check", 1_000_000)
