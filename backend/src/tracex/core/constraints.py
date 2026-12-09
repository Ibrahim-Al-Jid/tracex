"""Which unique constraint a database error named.

Three callers turn a unique violation into an answer of their own: two account writes (the username) and the report
ordinal. They used to read the driver's diagnostics three times, two of them without checking that the error was a unique
violation at all. This is the one reader. It takes any exception and imports no database library, so a module can use it
without reaching into the infrastructure layer.
"""

from __future__ import annotations

UNIQUE_VIOLATION_SQLSTATE = "23505"


def unique_violation(exc: BaseException) -> str | None:
    """The constraint a unique violation named, or ``None`` when the error is not one (or names none)."""
    diag = getattr(getattr(exc, "orig", None), "diag", None)
    if diag is None or getattr(diag, "sqlstate", None) != UNIQUE_VIOLATION_SQLSTATE:
        return None
    name = getattr(diag, "constraint_name", None)
    return name if isinstance(name, str) else None
