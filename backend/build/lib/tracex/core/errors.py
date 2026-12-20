"""The expected failures the domain and the API share, with a stable code and no HTTP in them.

A code is part of the public contract (a client branches on it), so it lives here next to the failure it names. Which
status a code answers is a transport decision and lives in :mod:`tracex.api.errors`; nothing in this module knows about
HTTP, so a module can raise these without importing the web layer.
"""

from __future__ import annotations


class DomainError(Exception):
    code = "bad_request"
    retryable = False

    def __init__(self, message: str | None = None, *, code: str | None = None) -> None:
        super().__init__(message or self.code)
        self.message = message or "Request could not be processed."
        if code:
            self.code = code


class Malformed(DomainError):
    code = "malformed_request"


class Unauthenticated(DomainError):
    code = "unauthenticated"


class Forbidden(DomainError):
    code = "forbidden"


class NotFound(DomainError):
    """Also used for inaccessible objects: no enumeration of foreign resources."""

    code = "not_found"

    def __init__(self) -> None:
        super().__init__("Resource not found.")


class CommitOnError(Exception):
    """Marker for an error whose request transaction must be committed before the error is returned.

    Used where the failure itself is the record: a rejected upload archive has to leave the intent closed.
    """


class Conflict(DomainError):
    code = "conflict"


class Gone(DomainError):
    """The object existed and is no longer available: a deleted project asked for after its restore window."""

    code = "gone"


class PayloadTooLarge(DomainError):
    code = "limit_exceeded"


class Unprocessable(DomainError):
    code = "unprocessable"


class QuotaExceeded(DomainError):
    code = "quota_exceeded"
    retryable = True


class Unavailable(DomainError):
    code = "unavailable"
    retryable = True


class SecretStoreRefused(DomainError):
    """The deployment's secret store refused access: a permission to fix, not a retry and not the caller's fault."""

    code = "secret_store_denied"


class NotImplementedYet(DomainError):
    code = "not_implemented"
