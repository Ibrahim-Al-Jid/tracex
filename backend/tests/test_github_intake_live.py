"""Credential-gated: the GitHub App intake route, end to end, against the real GitHub API (proof 2).

Everything else about the route is pinned with a stub client in ``test_github_intake.py``. This is the one test that
goes from ``POST /v1/github/installations`` through the real installation to ``POST /v1/projects/{id}/github-intakes``
and reads a real repository at a real commit into a project, then asks GitHub again for the same commit and gets the
stored bytes back instead of a second fetch.

Skipped unless all three variables are set:

    TRACEX_LIVE_GITHUB_APP_ID=...  TRACEX_LIVE_GITHUB_INSTALLATION_ID=...  TRACEX_LIVE_GITHUB_KEY_FILE=/path/to/app.pem
    optional: TRACEX_LIVE_GITHUB_REPO=owner/name (default: Ibrahim-Al-Jid/tracex)

The App key is read from the file, put into the test's own local encrypted secret store and referenced from settings;
the route reads it from there, exactly as a deployment does. Nothing here writes to GitHub: the App installation is
read-only, and the route only downloads.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import zipfile
from pathlib import Path

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from tests.helpers import KeyedClient
from tests.test_api_flow import ORIGIN, SECRET, env  # noqa: F401  (env is a fixture)
from tests.test_foundation_units import NOW

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.infrastructure.secrets.store import LocalSecretStore
from tracex.modules.identity import sessions
from tracex.security.session_policy import COOKIE_NAME, csrf_for, hash_token

APP_ID = os.environ.get("TRACEX_LIVE_GITHUB_APP_ID", "")
INSTALLATION = os.environ.get("TRACEX_LIVE_GITHUB_INSTALLATION_ID", "")
KEY_FILE = os.environ.get("TRACEX_LIVE_GITHUB_KEY_FILE", "")
REPO = os.environ.get("TRACEX_LIVE_GITHUB_REPO", "Ibrahim-Al-Jid/tracex")

pytestmark = pytest.mark.skipif(
    not (APP_ID and INSTALLATION and KEY_FILE and Path(KEY_FILE).is_file()),
    reason="needs TRACEX_LIVE_GITHUB_APP_ID, TRACEX_LIVE_GITHUB_INSTALLATION_ID and TRACEX_LIVE_GITHUB_KEY_FILE",
)


def test_the_route_reads_a_real_repository_at_a_real_commit(env, tmp_path):  # noqa: ANN001, F811
    eng, store, _ = env
    # The deployment's own shape: the key lives in the encrypted store and settings only name its reference.
    secrets = LocalSecretStore(tmp_path / "sec-gh", SECRET.encode())
    key_ref = secrets.put(Path(KEY_FILE).read_text(encoding="utf-8"))
    app = create_app(eng, Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                                   secret_store_dir=tmp_path / "sec-gh", github_app_id=APP_ID,
                                   github_app_key_ref=key_ref, github_timeout_seconds=30),
                     load_limits(), clock=lambda: NOW, store=store)
    with eng.begin() as c:
        account = c.execute(text("INSERT INTO accounts(email) VALUES ('gh-live@i.test') RETURNING id")).scalar_one()
        token = sessions.create_session(c, account, NOW, 3600)
    cl = KeyedClient(app, base_url=ORIGIN)
    cl.cookies.set(COOKIE_NAME, token)
    h = {"Origin": ORIGIN, "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(token))}

    # The installation is real: this asks GitHub for it and stores the permissions it reports.
    registered = cl.post("/v1/github/installations", json={"installation_id": INSTALLATION}, headers=h)
    assert registered.status_code == 201, registered.text
    connection_id = registered.json()["id"]
    assert registered.json()["state"] == "active"
    # The record's permissions column, pinned: GitHub reported a permission set and every level in it is read. The set
    # being non-empty is asserted too, because "every level is read" is also true of an empty one.
    permissions = registered.json()["permissions"]
    assert permissions, "GitHub reported no permissions for this installation"
    assert set(permissions.values()) == {"read"}, permissions

    pid = cl.post("/v1/projects", json={"name": "github-live"}, headers=h).json()["id"]
    aid = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": REPO}, headers=h).json()["id"]

    body = {"asset_id": aid, "github_connection_id": connection_id, "repository": REPO, "ref": "HEAD"}
    first = cl.post(f"/v1/projects/{pid}/github-intakes", json=body, headers={**h, "Idempotency-Key": "gh-live-1"})
    assert first.status_code == 201, first.text
    imported = first.json()
    assert len(imported["commit"]) == 40 and imported["ref"] == "HEAD" and imported["reused"] is False
    assert imported["repository"] == REPO

    # The same key is the same request: the stored answer comes back and GitHub is not asked again.
    replay = cl.post(f"/v1/projects/{pid}/github-intakes", json=body, headers={**h, "Idempotency-Key": "gh-live-1"})
    assert replay.status_code == 201 and replay.json() == imported
    assert replay.headers["Idempotency-Replayed"] == "true"

    # A new key at the commit HEAD resolved to is the same snapshot: the bytes are reused, not fetched and stored twice.
    again = cl.post(f"/v1/projects/{pid}/github-intakes",
                    json={**body, "ref": imported["commit"]}, headers={**h, "Idempotency-Key": "gh-live-2"})
    assert again.status_code == 201, again.text
    assert again.json()["reused"] is True and again.json()["commit"] == imported["commit"]

    with eng.connect() as c:
        rows = c.execute(text("SELECT digest, object_key, object_version, size_bytes, provenance "
                              "FROM artifact_versions ORDER BY created_at")).all()
    assert len(rows) == 2
    # One snapshot, stored once: the second import found the digest and reused the object instead of storing it again.
    assert rows[0].digest == rows[1].digest and rows[0].object_key == rows[1].object_key
    assert rows[0].object_version == rows[1].object_version and rows[0].size_bytes == rows[1].size_bytes
    provenance = rows[0].provenance["github"]
    assert provenance["commit"] == imported["commit"] and provenance["repository"] == REPO
    # The bytes are really there and are what the row says they are: a zip of the repository at that commit.
    stored = store.get(rows[0].object_key, rows[0].object_version)
    assert len(stored) == rows[0].size_bytes
    assert hashlib.sha256(stored).hexdigest() == rows[0].digest
    assert zipfile.ZipFile(io.BytesIO(stored)).namelist()
    # A run record quotes these, so the numbers can be checked by anyone. Off unless a path is named.
    if dump := os.environ.get("TRACEX_LIVE_GITHUB_DUMP"):
        Path(dump).write_text(json.dumps({
            "repository": REPO, "installation_id": INSTALLATION, "ref": imported["ref"],
            "commit": imported["commit"], "artifact_id": imported["artifact_id"],
            "artifact_version_id": imported["artifact_version_id"], "size_bytes": rows[0].size_bytes,
            "digest": rows[0].digest, "files": len(zipfile.ZipFile(io.BytesIO(stored)).namelist()),
            "permissions": permissions,
            "reused_on_second_import": again.json()["reused"], "provenance": provenance,
        }, indent=1, sort_keys=True), encoding="utf-8")
