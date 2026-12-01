"""Password reset tokens. Only the SHA-256 of a token is stored; a token is single use and expires.

Delivery is an interface with NO real implementation: the project has no mail or messaging channel yet
(ADR-015, known gaps). The default does nothing, and the token is never logged.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta
from typing import Protocol

from sqlalchemy import Connection, text

from tracex.core.ids import new_token
from tracex.security.session_policy import hash_token


class ResetDelivery(Protocol):
    def deliver(self, email: str, token: str) -> None: ...


class NullResetDelivery:
    """Placeholder: discards the token. A real channel must replace it before password reset can work for users."""

    def deliver(self, email: str, token: str) -> None:
        return None


class DevLogResetDelivery:
    """DEVELOPMENT ONLY (product owner's call, 2026-12-01): writes the token to the server log so a developer can finish a reset.
    Never selected unless TRACEX_ENVIRONMENT is exactly "development". Production needs a real delivery channel (known gaps)."""

    def deliver(self, email: str, token: str) -> None:
        logging.getLogger("tracex.dev").warning("DEV ONLY password reset token for %s: %s", email, token)


def default_delivery(environment: str) -> ResetDelivery:
    return DevLogResetDelivery() if environment == "development" else NullResetDelivery()


def issue(conn: Connection, account_id: uuid.UUID, now: datetime, ttl_seconds: int) -> str:
    conn.execute(text("UPDATE password_reset_tokens SET used_at=:n WHERE account_id=:a AND used_at IS NULL"), {"n": now, "a": account_id})
    token = new_token(32)
    conn.execute(
        text("INSERT INTO password_reset_tokens(account_id, token_hash, expires_at) VALUES (:a,:h,:e)"),
        {"a": account_id, "h": hash_token(token), "e": now + timedelta(seconds=ttl_seconds)},
    )
    return token


def consume(conn: Connection, token: str, now: datetime) -> uuid.UUID | None:
    """Atomically marks the token used. Returns the account id, or None for an unknown, used or expired token."""
    if not token or len(token) > 200:
        return None
    row = conn.execute(
        text("UPDATE password_reset_tokens SET used_at=:n WHERE token_hash=:h AND used_at IS NULL "
             "AND expires_at > :n RETURNING account_id"),
        {"n": now, "h": hash_token(token)},
    ).first()
    return row.account_id if row else None
