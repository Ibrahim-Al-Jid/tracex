"""Session token hashing, CSRF binding and origin checks (Blueprint 06 'Identity and session enforcement')."""

from __future__ import annotations

import hashlib
import hmac

COOKIE_NAME = "tx_session"
CSRF_HEADER = "x-csrf-token"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def csrf_for(secret: bytes, token_hash: str) -> str:
    """CSRF token bound to the session (changes when the session id rotates)."""
    return hmac.new(secret, b"csrf:" + token_hash.encode(), hashlib.sha256).hexdigest()


def csrf_ok(secret: bytes, token_hash: str, supplied: str | None) -> bool:
    return bool(supplied) and hmac.compare_digest(csrf_for(secret, token_hash), supplied or "")


def origin_ok(origin: str | None, allowed: list[str]) -> bool:
    """Cross-origin mutations are denied by default; a missing Origin is denied too."""
    return origin is not None and origin in allowed
