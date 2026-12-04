"""Installation records and the revoked-access rule.

A connection is ``active`` while GitHub lets TraceX read the installation and ``revoked`` once it does not. Revocation
is learned two ways: GitHub says so when the installation is registered, or when its repositories are listed later.
In the second case the row is updated and the change is committed even though the request answers an error, so the
next list does not ask GitHub again.
"""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, text

from tracex.core.errors import CommitOnError, Conflict, NotFound, Unavailable, Unprocessable
from tracex.core.ids import parse_id
from tracex.modules.github_intake.client import (
    AccessRevoked,
    GitHubClient,
    GitHubUnavailable,
    Installation,
    Repository,
)
from tracex.security import audit

REVOKED_CODE = "github_access_revoked"


class GitHubAccessRevoked(Conflict, CommitOnError):
    code = REVOKED_CODE


def view(row: Any) -> dict[str, Any]:
    return {"id": str(row.id), "installation_id": row.install_id, "permissions": row.permissions, "state": row.state,
            "created_at": row.created_at.isoformat()}


def only_reads(permissions: dict[str, str]) -> bool:
    return all(level == "read" for level in permissions.values())


def register_installation(conn: Connection, client: GitHubClient, account_id: UUID, installation_id: str) -> Any:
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
