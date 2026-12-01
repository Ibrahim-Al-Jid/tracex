"""Opaque identifiers. IDs are UUIDs serialized as strings; authorization never relies on them."""

from __future__ import annotations

import secrets
import uuid


def new_id() -> uuid.UUID:
    return uuid.uuid4()


def parse_id(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(value)
    except (ValueError, AttributeError, TypeError):
        return None


def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)
