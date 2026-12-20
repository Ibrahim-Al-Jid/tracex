"""Which unique constraint a database error named.

Three callers turn a unique violation into an answer of their own: two account writes (the username) and the report
ordinal. They used to read the driver's diagnostics three times, two of them without checking that the error was a unique
violation at all. This is the one reader. It takes any exception and imports no database library, so a module can use it
without reaching into the infrastructure layer.
"""

from __future__ import annotations

from typing import Any

UNIQUE_VIOLATION_SQLSTATE = "23505"

#: Where a driver puts the SQLSTATE and the constraint name. psycopg3 raises ``orig.diag`` (a ``Diagnostics``) with
#: ``sqlstate``; psycopg2 puts ``pgcode`` on the exception itself and the constraint on its own ``diag``; asyncpg raises
#: with ``sqlstate`` and ``constraint_name`` on the exception. The reader below asks both holders for both spellings
#: rather than assuming the driver that happened to be installed, and ``tests/test_unique_violation.py`` proves each one
#: with a stand-in error shaped like that driver's.
_SQLSTATE_ATTRIBUTES = ("sqlstate", "pgcode")
_CONSTRAINT_ATTRIBUTES = ("constraint_name",)


def _holders(exc: BaseException) -> tuple[Any, ...]:
    orig = getattr(exc, "orig", None)
    return (getattr(orig, "diag", None), orig)


def _first(holder: Any, attributes: tuple[str, ...]) -> str | None:
    for attribute in attributes:
        value = getattr(holder, attribute, None)
        if isinstance(value, str):
            return value
    return None


def unique_violation(exc: BaseException) -> str | None:
    """The constraint a unique violation named, or ``None`` when the error is not one (or names none)."""
    holders = _holders(exc)
    if not any(_first(holder, _SQLSTATE_ATTRIBUTES) == UNIQUE_VIOLATION_SQLSTATE for holder in holders):
        return None
    for holder in holders:
        name = _first(holder, _CONSTRAINT_ATTRIBUTES)
        if name is not None:
            return name
    return None
