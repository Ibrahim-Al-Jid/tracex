"""The model connection's own lifecycle: the stored key, what happens to it when the request ends, and the rows.

The HTTP layer used to hold this: the router saved the key, queued its compensation on the connection and wrote the
row. It lives here so the route keeps the request, the idempotency key and the response, and so the compensation is
owned by the module that owns the reference it compensates for.
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any

from sqlalchemy import Connection, text

from tracex.core.errors import SecretStoreRefused, Unavailable
from tracex.infrastructure.secrets.store import SecretStore, SecretStoreDenied, SecretStoreUnavailable
from tracex.modules.model_connections.verification import owned_connection
from tracex.security import audit

log = logging.getLogger(__name__)

#: Key on the request's connection: the secret references this transaction created or replaced, as (new, old). A
#: committed request keeps the new reference and deletes the old one; a rolled back request keeps the old one and
#: deletes the reference it wrote, which nothing else can see.
PENDING_CONNECTION_CHANGES = "pending_model_connection_changes"

_CREATE = text(
    "INSERT INTO model_connections(account_id,provider,secret_ref,capability,status) "
    "VALUES (:a,:p,:s,CAST(:c AS jsonb),'pending_verification') "
    "RETURNING id,provider,status,capability,created_at"
)
_ROTATE = text(
    "UPDATE model_connections SET secret_ref=:s, status='pending_verification', updated_at=now(), "
    "verification_attempt_id=NULL, verification_deadline=NULL, verified_at=NULL, "
    "verification_error_code=NULL, verification_duration_ms=NULL "
    "WHERE id=:i AND account_id=:a RETURNING id,provider,status,capability,created_at"
)
_REVOKE = text(
    "UPDATE model_connections SET status='revoked', revoked_at=now(), updated_at=now(), "
    "verification_attempt_id=NULL, verification_deadline=NULL WHERE id=:i"
)


def save_key(secrets: SecretStore, key: str) -> str:
    """Store one provider key and return its reference. The key itself is never returned or logged."""
    try:
        return secrets.put(key)
    except SecretStoreDenied:
        # The store refused the deployment's own access: retrying cannot fix a permission, and the key is not the
        # problem, so this is not the retry-later answer a store that did not answer gets.
        raise SecretStoreRefused(
            "The credential store refused the deployment's access. Fix the store permission before saving a key."
        ) from None
    except (OSError, SecretStoreUnavailable):
        raise Unavailable("The model key could not be stored.") from None


def finish_secret_changes(conn: Connection, secrets: SecretStore, *, committed: bool) -> None:
    """Delete the reference this request no longer needs, once its outcome is known.

    A failure here is logged and nothing else: the row the request wrote is already the record, and deleting a
    reference twice or failing to delete one leaves an orphan, never a live key that a connection still points at.
    """
    for new_ref, old_ref in conn.info.pop(PENDING_CONNECTION_CHANGES, []):
        ref = old_ref if committed else new_ref
        if ref is not None:
            try:
                secrets.delete(ref)
            except Exception:  # noqa: BLE001 - the request has already succeeded or failed; this is cleanup
                log.warning("Model connection secret cleanup failed.")


def create(conn: Connection, *, secrets: SecretStore, account_id: uuid.UUID, provider: str, api_key: str,
           capability: dict[str, Any]) -> Any:
    """Store the key, then write the connection that points at it. The caller has already checked the provider."""
    ref = save_key(secrets, api_key)
    conn.info.setdefault(PENDING_CONNECTION_CHANGES, []).append((ref, None))
    row = conn.execute(_CREATE, {"a": account_id, "p": provider, "s": ref, "c": json.dumps(capability)}).one()
    audit.record(conn, event_type="model_connection.create", outcome="allowed", actor_id=account_id, target_id=str(row.id))
    return row


def rotate(conn: Connection, *, secrets: SecretStore, account_id: uuid.UUID, connection_id: str, api_key: str) -> Any:
    """Replace the stored key. The connection goes back to pending_verification and must be verified again."""
    row = owned_connection(conn, account_id, connection_id, lock=True)
    new_ref = save_key(secrets, api_key)
    conn.info.setdefault(PENDING_CONNECTION_CHANGES, []).append((new_ref, row.secret_ref))
    updated = conn.execute(_ROTATE, {"s": new_ref, "i": row.id, "a": account_id}).one()
    audit.record(conn, event_type="model_connection.rotate", outcome="allowed", actor_id=account_id, target_id=str(row.id))
    return updated


def revoke(conn: Connection, *, account_id: uuid.UUID, connection_id: str) -> Any:
    """Revoke the connection, drop its key, and stop naming it as the account's default.

    The row stays, so a verification history still names it. The default goes in the same transaction, because a
    default that names a revoked connection is what made the review screen offer a model the scan could no longer
    resolve: the route answered a bare 404, which reads as "your project is gone" rather than "that connection was
    revoked" (ERR-27). A default naming some other connection is left alone.
    """
    row = owned_connection(conn, account_id, connection_id, lock=True)
    conn.info.setdefault(PENDING_CONNECTION_CHANGES, []).append((None, row.secret_ref))
    conn.execute(_REVOKE, {"i": row.id})
    conn.execute(text("UPDATE accounts SET default_model=NULL, updated_at=now() "
                      "WHERE id=:a AND default_model->>'connection_id' = :c"), {"a": account_id, "c": str(row.id)})
    audit.record(conn, event_type="model_connection.revoke", outcome="allowed", actor_id=account_id, target_id=str(row.id))
    return row
