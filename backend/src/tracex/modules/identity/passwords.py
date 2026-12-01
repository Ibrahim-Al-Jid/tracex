"""Password hashing (argon2id) and credential checks (ADR-015).

Only the encoded argon2id hash is stored (it carries its own salt and parameters). Plaintext passwords are never
logged, audited or returned. Unknown emails are verified against a dummy hash so timing does not reveal them.
"""

from __future__ import annotations

import re

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher()  # argon2-cffi defaults: argon2id, RFC 9106 low-memory profile
_DUMMY_HASH = _hasher.hash("tracex-dummy-password-for-timing")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(encoded: str | None, password: str) -> bool:
    """Always performs one verification, against a dummy hash when there is no real one."""
    try:
        return _hasher.verify(encoded or _DUMMY_HASH, password) and encoded is not None
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(encoded: str) -> bool:
    return _hasher.check_needs_rehash(encoded)


def normalise_email(raw: str) -> str | None:
    email = raw.strip().lower()
    return email if 3 <= len(email) <= 254 and _EMAIL.match(email) else None
