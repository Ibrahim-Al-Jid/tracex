"""Installation records and the revoked-access rule.

A connection is ``active`` while GitHub lets TraceX read the installation and ``revoked`` once it does not. Revocation
is learned two ways: GitHub says so when the installation is registered, or when its repositories are listed later.
In the second case the row is updated and the change is committed even though the request answers an error, so the
next list does not ask GitHub again.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, text

from tracex.core.errors import CommitOnError, Conflict, NotFound, PayloadTooLarge, Unavailable, Unprocessable
from tracex.core.ids import new_id, parse_id
from tracex.core.limits import Limits
from tracex.infrastructure.storage.objects import ObjectStore, ObjectStoreError
from tracex.modules.github_intake.archive import unwrap_and_normalise
from tracex.modules.github_intake.client import (
    AccessRevoked,
    ArchiveTooLarge,
    GitHubClient,
    GitHubUnavailable,
    Installation,
    RefListing,
    RefNotFound,
    Repository,
    RepositoryNotGranted,
)
from tracex.modules.ingestion.validators.archive import ArchiveRejected, validate_zip
from tracex.security import audit

REVOKED_CODE = "github_access_revoked"


class GitHubAccessRevoked(Conflict, CommitOnError):
    code = REVOKED_CODE


def view(row: Any) -> dict[str, Any]:
    return {"id": str(row.id), "installation_id": row.install_id, "permissions": row.permissions, "state": row.state,
            "created_at": row.created_at.isoformat()}


def only_reads(permissions: dict[str, str]) -> bool:
    """Every reported permission level is `read`, and at least one was reported.

    An empty set is refused rather than accepted: ``all()`` over nothing is true, so an installation that reported no
    permissions at all would have passed a check meant to keep write access out. A set nobody reported is not evidence
    of read-only access, and the intake fails closed everywhere else, so it does here too.
    """
    return bool(permissions) and all(level == "read" for level in permissions.values())


def fetch_installation(client: GitHubClient, installation_id: str) -> Installation:
    """Ask GitHub for one installation and hold it to the read-only rule, with no connection in hand.

    The answer arrives over the network, so it is fetched before a transaction is opened: a transaction held across
    the call sits idle until GitHub answers, and PostgreSQL terminates a session idle in a transaction past the
    deployment's bound (ERR-24). ``store_installation`` writes what this returns.
    """
    try:
        found: Installation = client.get_installation(installation_id)
    except AccessRevoked:
        raise Unprocessable("GitHub does not give TraceX access to this installation.", code=REVOKED_CODE) from None
    except GitHubUnavailable:
        raise Unavailable("GitHub could not be reached.") from None
    if found.suspended:
        raise Unprocessable("This installation is suspended on GitHub.", code=REVOKED_CODE)
    if not only_reads(found.permissions):
        raise Unprocessable("The installation grants more than read access. Reinstall with read-only permissions.",
                            code="github_permissions_not_read_only")
    return found


def store_installation(conn: Connection, account_id: UUID, installation_id: str, found: Installation) -> Any:
    """Record an installation ``fetch_installation`` returned: one statement, one audit row, in the caller's transaction."""
    row = conn.execute(
        text("INSERT INTO github_connections(account_id, install_id, permissions, state) "
             "VALUES (:a, :i, CAST(:p AS jsonb), 'active') "
             "ON CONFLICT (account_id, install_id) DO UPDATE SET permissions=EXCLUDED.permissions, state='active', "
             "updated_at=now() RETURNING id, install_id, permissions, state, created_at"),
        {"a": account_id, "i": installation_id, "p": json.dumps(found.permissions)}).one()
    audit.record(conn, event_type="github_connection.register", outcome="allowed", actor_id=account_id, target_id=str(row.id))
    return row


def owned_installation(conn: Connection, account_id: UUID, connection_id: str) -> Any:
    cid = parse_id(connection_id)
    row = None
    if cid is not None:
        row = conn.execute(
            text("SELECT id, install_id, permissions, state, created_at FROM github_connections "
                 "WHERE id=:i AND account_id=:a FOR UPDATE"), {"i": cid, "a": account_id}).first()
    if row is None:
        raise NotFound()
    return row


def repositories(conn: Connection, client: GitHubClient, account_id: UUID, connection_id: str) -> list[Repository]:
    row = owned_installation(conn, account_id, connection_id)
    if row.state == "revoked":
        raise GitHubAccessRevoked("GitHub no longer gives TraceX access to this installation.")
    try:
        return client.list_repositories(row.install_id)
    except AccessRevoked:
        conn.execute(text("UPDATE github_connections SET state='revoked', updated_at=now() WHERE id=:i"), {"i": row.id})
        audit.record(conn, event_type="github_connection.revoked", outcome="allowed", actor_id=account_id, target_id=str(row.id))
        raise GitHubAccessRevoked("GitHub no longer gives TraceX access to this installation.") from None
    except GitHubUnavailable:
        raise Unavailable("GitHub could not be reached.") from None


def available_installations(conn: Connection, client: GitHubClient, account_id: UUID) -> list[dict[str, Any]]:
    """The installations GitHub reports for this App that this account may connect.

    Discovery is what replaces typing a numeric id. ``GET /app/installations`` is App-level, so the answer covers every
    account that installed the App, not only the caller, and an installation another account already registered is not
    listed at all: held-by-someone-else and does-not-exist have to look the same, or this route becomes a directory of
    the other accounts on the App, which is exactly what the authorization layer promises it is not (ERR-04). The
    caller's own installations stay listed and are marked registered.
    """
    try:
        found = client.list_installations()
    except (AccessRevoked, GitHubUnavailable):
        raise Unavailable("GitHub could not be reached.") from None
    if not found:
        return []
    rows = conn.execute(text("SELECT install_id, account_id FROM github_connections WHERE install_id = ANY(:ids)"),
                        {"ids": [i.installation_id for i in found]}).all()
    mine = {r.install_id for r in rows if r.account_id == account_id}
    elsewhere = {r.install_id for r in rows if r.account_id != account_id}
    return [{"installation_id": i.installation_id, "permissions": i.permissions, "suspended": i.suspended,
             "registered": i.installation_id in mine, "read_only": only_reads(i.permissions),
             "account_login": i.account_login, "account_type": i.account_type}
            for i in found if i.installation_id not in elsewhere]


def refs(conn: Connection, client: GitHubClient, account_id: UUID, connection_id: str,
         full_name: str) -> RefListing:
    """The branches and tags of one granted repository, so a screen can offer them instead of a blank box."""
    row = open_installation(conn, account_id, connection_id)
    try:
        return client.list_refs(row.install_id, full_name)
    except RepositoryNotGranted:
        raise Unprocessable("This installation was not granted that repository.",
                            code="github_repository_not_granted") from None
    except AccessRevoked:
        mark_revoked(conn, account_id, row.id)
        raise GitHubAccessRevoked("GitHub no longer gives TraceX access to this installation.") from None
    except GitHubUnavailable:
        raise Unavailable("GitHub could not be reached.") from None


def resolve_ref(conn: Connection, client: GitHubClient, account_id: UUID, connection_id: str, full_name: str,
                wanted: str) -> Any:
    """The immutable commit a branch, tag or commit id names right now, resolved before anything is imported."""
    row = open_installation(conn, account_id, connection_id)
    try:
        return client.resolve_ref(row.install_id, full_name, wanted)
    except RepositoryNotGranted:
        raise Unprocessable("This installation was not granted that repository.",
                            code="github_repository_not_granted") from None
    except RefNotFound:
        raise Unprocessable("That branch, tag or commit does not exist in the repository.",
                            code="github_ref_not_found") from None
    except AccessRevoked:
        mark_revoked(conn, account_id, row.id)
        raise GitHubAccessRevoked("GitHub no longer gives TraceX access to this installation.") from None
    except GitHubUnavailable:
        raise Unavailable("GitHub could not be reached.") from None


@dataclass(frozen=True)
class Snapshot:
    """What GitHub returned for one repository at one commit, normalised and validated, with its digest."""

    commit: str
    data: bytes
    digest: str


def open_installation(conn: Connection, account_id: UUID, github_connection_id: str) -> Any:
    """The caller's installation row, or the revoked answer. Phase one of an import: a short read, no GitHub call."""
    row = owned_installation(conn, account_id, github_connection_id)
    if row.state == "revoked":
        raise GitHubAccessRevoked("GitHub no longer gives TraceX access to this installation.")
    return row


def mark_revoked(conn: Connection, account_id: UUID, installation_row_id: UUID) -> None:
    conn.execute(text("UPDATE github_connections SET state='revoked', updated_at=now() WHERE id=:i"),
                 {"i": installation_row_id})
    audit.record(conn, event_type="github_connection.revoked", outcome="allowed", actor_id=account_id,
                 target_id=str(installation_row_id))


def read_snapshot(client: GitHubClient, limits: Limits, *, install_id: str, full_name: str, wanted: str) -> Snapshot:
    """Fetch, unwrap and validate one repository at one commit. Holds no database connection: it can take as long as
    GitHub takes (up to three bounded calls), and nothing else waits on it.

    ``AccessRevoked`` is not translated here: the caller records it in its own transaction and then answers.
    """
    try:
        pinned = client.fetch_snapshot(install_id, full_name, wanted, limits.zip_max_compressed_bytes)
    except RepositoryNotGranted:
        raise Unprocessable("This installation was not granted that repository.", code="github_repository_not_granted") from None
    except RefNotFound:
        raise Unprocessable("That branch, tag or commit does not exist in the repository.", code="github_ref_not_found") from None
    except ArchiveTooLarge:
        raise PayloadTooLarge("The repository archive exceeds the upload size limit.") from None
    except GitHubUnavailable:
        raise Unavailable("GitHub could not be reached.") from None
    try:
        data = unwrap_and_normalise(pinned.data, limits)
        validate_zip(data, limits)
    except ArchiveRejected as exc:
        raise Unprocessable(f"Repository archive rejected: {exc.code}", code="archive_rejected") from None
    return Snapshot(pinned.commit, data, hashlib.sha256(data).hexdigest())


def store_snapshot(conn: Connection, store: ObjectStore, *, account_id: UUID, project_id: UUID, asset_id: UUID,
                   row: Any, full_name: str, wanted: str, snapshot: Snapshot) -> dict[str, Any]:
    """Keep a snapshot as an artifact, exactly as an uploaded archive is kept.

    The same commit is stored once per project (the archive is normalised, so its digest depends only on the files),
    and a second import of it reuses the bytes.
    """
    existing = conn.execute(
        text("SELECT object_key, object_version FROM artifact_versions WHERE project_id=:p AND digest=:d "
             "ORDER BY created_at, id LIMIT 1"), {"p": project_id, "d": snapshot.digest}).first()
    if existing is not None:
        key, version, reused = existing.object_key, existing.object_version, True
    else:
        try:
            stored = store.put(f"projects/{project_id}/artifacts/github-{new_id()}.zip", snapshot.data)
        except ObjectStoreError:
            raise Unprocessable("Object could not be stored.") from None
        key, version, reused = stored.key, stored.version, False
    art = conn.execute(
        text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,'zip',:l) RETURNING id"),
        {"p": project_id, "a": asset_id, "l": "github"}).scalar_one()
    version_id = conn.execute(
        text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes,provenance) "
             "VALUES (:p,:a,:k,:v,:d,:s,CAST(:prov AS jsonb)) RETURNING id"),
        {"p": project_id, "a": art, "k": key, "v": version, "d": snapshot.digest, "s": len(snapshot.data),
         "prov": json.dumps({"github": {"repository": full_name, "commit": snapshot.commit, "ref": wanted,
                                        "installation_id": row.install_id}, "reused": reused})}).scalar_one()
    audit.record(conn, event_type="github_intake.import", outcome="allowed", actor_id=account_id, target_id=str(version_id))
    return {"artifact_id": str(art), "artifact_version_id": str(version_id), "reused": reused,
            "repository": full_name, "commit": snapshot.commit, "ref": wanted}
