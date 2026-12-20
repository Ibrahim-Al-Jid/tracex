"""Idempotency-Key handling shared by every side-effect mutation (ADR-026).

Blueprint 03 (REST interface baseline) asks every mutation with side effects to carry an ``Idempotency-Key``
and a payload digest, and to answer 409 when the same key arrives with a different payload. This module
implements that once, so the routes only say what their request payload is:

* The key is required, 8 to 128 characters, and scoped to (actor, action, project or account).
* The first successful request is recorded with a keyed digest of its payload and the response it produced.
* A retry with the same key and the same payload replays that response unchanged, with
  ``Idempotency-Replayed: true``.
* A retry with the same key and a different payload is a 409 conflict and writes nothing.
* A failed attempt records nothing, so a client can correct the request and retry with the same key.

Concurrent retries are serialised by a transaction-scoped advisory lock on the record's identity: the second
request waits for the first to commit and then replays it, instead of both writing.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Header
from fastapi.responses import JSONResponse, Response
from sqlalchemy import Connection, text

from tracex.core.errors import Conflict

KEY_HEADER = "Idempotency-Key"
REPLAYED_HEADER = "Idempotency-Replayed"
KEY_MIN_LENGTH = 8
KEY_MAX_LENGTH = 128


#: The header parameter every side-effect mutation declares. Required, and bounded in the contract, so a
#: client that forgets it is rejected before anything is read or written.
IdempotencyKey = Annotated[str, Header(
    alias=KEY_HEADER, min_length=KEY_MIN_LENGTH, max_length=KEY_MAX_LENGTH,
    description="Client-generated key, 8 to 128 characters. Reusing it with the same request replays the "
                "first result; reusing it with a different request is a 409 conflict.",
)]


def payload_digest(secret: bytes, payload: Any) -> str:
    """Keyed digest of the request payload.

    Keyed with the server secret so a stored digest is not a cheap oracle for a payload that carried a secret,
    such as a model provider key.
    """
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hmac.new(secret, canonical, hashlib.sha256).hexdigest()


@dataclass(frozen=True)
class Stored:
    """The response of the first successful request: what a retry replays."""

    status_code: int
    body: Any


@dataclass(frozen=True)
class Idempotency:
    conn: Connection
    account_id: uuid.UUID
    project_id: uuid.UUID | None
    scope_id: uuid.UUID
    action: str
    key: str
    digest: str

    def stored(self) -> Stored | None:
        """The recorded result for this key, or None when the key is unused.

        Raises ``Conflict`` when the key was used for a different payload: that is a client error, never a
        second write.
        """
        row = self.conn.execute(
            text("SELECT request_digest, status_code, response_body FROM idempotency_records "
                 "WHERE account_id=:a AND action=:act AND scope_id=:s AND idempotency_key=:k"),
            {"a": self.account_id, "act": self.action, "s": self.scope_id, "k": self.key},
        ).first()
        if row is None:
            return None
        if not hmac.compare_digest(row.request_digest, self.digest):
            raise Conflict("Idempotency-Key was already used with a different request.")
        return Stored(row.status_code, row.response_body)

    def record(self, *, status_code: int, body: Any = None) -> None:
        """Store the result of the write that just happened, in the same transaction.

        The body is stored as JSON and replayed as JSON, so it has to be JSON-serialisable. It used to be encoded with
        ``default=str``, which turned a pydantic model into its ``str()``: the write looked fine and the retry then
        answered a string where the first response answered an object. The encoding fails here instead, naming the
        action, because a body that cannot round-trip is the caller's mistake and silence is the one wrong answer.
        """
        try:
            encoded = json.dumps(body)
        except TypeError as exc:
            raise TypeError(
                f"the recorded body of {self.action!r} is not JSON-serialisable ({exc}); pass a dict - a pydantic "
                "model's model_dump() - so that a replay answers the same shape as the first response") from exc
        self.conn.execute(
            text("INSERT INTO idempotency_records(account_id,project_id,scope_id,action,idempotency_key,"
                 "request_digest,status_code,response_body) VALUES (:a,:p,:s,:act,:k,:d,:c,CAST(:b AS jsonb))"),
            {"a": self.account_id, "p": self.project_id, "s": self.scope_id, "act": self.action, "k": self.key,
             "d": self.digest, "c": status_code, "b": encoded},
        )

    def replay(self, stored: Stored) -> Response:
        """Return the first response again, marked as a replay so a client can tell the two apart."""
        headers = {REPLAYED_HEADER: "true"}
        if stored.body is None:
            return Response(status_code=stored.status_code, headers=headers)
        return JSONResponse(status_code=stored.status_code, content=stored.body, headers=headers)


def begin(conn: Connection, *, secret: bytes, account_id: uuid.UUID, action: str, key: str,
          payload: Any, project_id: uuid.UUID | None = None) -> Idempotency:
    """Lock this key, then hand back the handle used to look up and record the result.

    ``payload`` is everything that identifies the request: the body fields plus the target identifier the
    action writes to. A retry with a different target is a different request, so it conflicts.
    """
    scope_id = project_id or account_id
    _lock(conn, f"{account_id}:{action}:{scope_id}:{key}")
    return Idempotency(conn, account_id, project_id, scope_id, action, key, payload_digest(secret, payload))


def _lock(conn: Connection, identity: str) -> None:
    """Transaction-scoped advisory lock on the key's identity, released at commit or rollback.

    PostgreSQL only; a database without advisory locks (an in-memory test database) keeps the unique
    constraint as its guard.
    """
    if conn.dialect.name != "postgresql":
        return
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": identity})
