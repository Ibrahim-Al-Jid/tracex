"""Structured API errors: ``{code,message,request_id,retryable}`` and nothing else (no traces)."""

from __future__ import annotations


class ApiError(Exception):
    status_code = 400
    code = "bad_request"
    retryable = False

    def __init__(self, message: str | None = None, *, code: str | None = None) -> None:
        super().__init__(message or self.code)
        self.message = message or "Request could not be processed."
        if code:
            self.code = code


class Malformed(ApiError):
    status_code = 400
    code = "malformed_request"


class Unauthenticated(ApiError):
    status_code = 401
    code = "unauthenticated"


class Forbidden(ApiError):
    status_code = 403
    code = "forbidden"


class NotFound(ApiError):
    """Also used for inaccessible objects: no enumeration of foreign resources."""

    status_code = 404
    code = "not_found"

    def __init__(self) -> None:
        super().__init__("Resource not found.")


class CommitOnError(Exception):
    """Marker for an error whose request transaction must be committed before the error is returned.

    Used where the failure itself is the record: a rejected upload archive has to leave the intent closed.
    """


class Conflict(ApiError):
    status_code = 409
    code = "conflict"


class Gone(ApiError):
    """The object existed and is no longer available: a deleted project asked for after its restore window."""

    status_code = 410
    code = "gone"


class PayloadTooLarge(ApiError):
    status_code = 413
    code = "limit_exceeded"


class Unprocessable(ApiError):
    status_code = 422
    code = "unprocessable"


class QuotaExceeded(ApiError):
    status_code = 429
    code = "quota_exceeded"
    retryable = True


class Unavailable(ApiError):
    status_code = 503
    code = "unavailable"
    retryable = True


class NotImplementedYet(ApiError):
    status_code = 501
    code = "not_implemented"
