from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import Connection, text

from tracex.core.ids import new_token
from tracex.security.authorization import Principal
from tracex.security.session_policy import hash_token


def create_session(conn: Connection, account_id: uuid.UUID, now: datetime, ttl_seconds: int) -> str:
    """Always issues a fresh opaque id (rotation after login). Only the hash is stored."""
    token = new_token(32)
    conn.execute(
        text("INSERT INTO sessions(account_id, token_hash, expires_at, created_at) VALUES (:a,:h,:e,:c)"),
        {"a": account_id, "h": hash_token(token), "e": now + timedelta(seconds=ttl_seconds), "c": now},
    )
    return token


def resolve(conn: Connection, token: str | None, now: datetime) -> Principal | None:
    if not token or len(token) > 200:
        return None
    h = hash_token(token)
    row = conn.execute(
        text(
            "SELECT s.id, s.account_id FROM sessions s JOIN accounts a ON a.id = s.account_id "
            "WHERE s.token_hash=:h AND s.revoked_at IS NULL AND s.expires_at > :now AND a.status='active'"
        ),
        {"h": h, "now": now},
    ).first()
    return Principal(row.account_id, row.id, h) if row else None


def revoke(conn: Connection, token_hash: str, now: datetime) -> None:
    conn.execute(text("UPDATE sessions SET revoked_at=:n WHERE token_hash=:h AND revoked_at IS NULL"), {"n": now, "h": token_hash})


def revoke_all_for_account(conn: Connection, account_id: uuid.UUID, now: datetime) -> int:
    return conn.execute(
        text("UPDATE sessions SET revoked_at=:n WHERE account_id=:a AND revoked_at IS NULL"), {"n": now, "a": account_id}
    ).rowcount
