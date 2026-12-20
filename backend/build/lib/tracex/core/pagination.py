"""Cursor pagination (Blueprint 03, REST interface baseline: cursor pagination with bounded page sizes).

A cursor is an opaque, signed token holding the sort key of the last item on the previous page. The next page is a
keyset query (``WHERE (a, b) > (:a, :b)``), so it stays correct when rows are added between requests and its cost does
not grow with the page number. The token is bound to a scope string (the list and its owner), so a cursor from one
list cannot be replayed on another or by another account. A tampered, foreign or malformed cursor is a 400.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from tracex.core.errors import Malformed
from tracex.core.limits import Limits

_TAG_BYTES = 16


def page_size(limits: Limits, requested: int | None) -> int:
    """Default when absent, clamped to the maximum. Values below 1 are rejected by the route's Query(ge=1)."""
    if requested is None:
        return limits.page_size_default
    return min(requested, limits.page_size_max)


def _tag(secret: bytes, scope: str, payload: bytes) -> bytes:
    return hmac.new(secret, b"cursor\0" + scope.encode() + b"\0" + payload, hashlib.sha256).digest()[:_TAG_BYTES]


def encode_cursor(secret: bytes, scope: str, key: Sequence[str]) -> str:
    payload = json.dumps(list(key), separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(_tag(secret, scope, payload) + payload).decode().rstrip("=")


def decode_cursor(secret: bytes, scope: str, cursor: str, parts: int) -> list[str]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        tag, payload = raw[:_TAG_BYTES], raw[_TAG_BYTES:]
        if not hmac.compare_digest(tag, _tag(secret, scope, payload)):
            raise ValueError("signature")
        key = json.loads(payload)
        if not isinstance(key, list) or len(key) != parts or not all(isinstance(k, str) for k in key):
            raise ValueError("shape")
        return key
    except (ValueError, binascii.Error, UnicodeDecodeError) as exc:
        raise Malformed("Invalid cursor.", code="invalid_cursor") from exc


@dataclass(frozen=True)
class Page:
    """Rows for one page plus the cursor of the next, or None on the last page."""

    rows: list[Any]
    next_cursor: str | None


def paginate(rows: Sequence[Any], size: int, secret: bytes, scope: str, key_of: Any) -> Page:
    """``rows`` was fetched with LIMIT size + 1; the extra row only proves there is a next page."""
    has_more = len(rows) > size
    page = list(rows[:size])
    nxt = encode_cursor(secret, scope, key_of(page[-1])) if has_more and page else None
    return Page(page, nxt)


def ts_key(value: datetime) -> str:
    return value.isoformat()
