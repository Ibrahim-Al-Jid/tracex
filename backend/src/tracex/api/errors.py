"""The HTTP side of the domain errors: which status a code answers, and nothing else.

`core.errors` defines the expected failures with a stable code; this module is the only place that decides what status
each code answers. A code with no entry here is a mistake, not a client error, so it answers 500 with the generic code
rather than a guessed status: an unmapped code means someone raised a failure the transport never learned about.
"""

from __future__ import annotations

from typing import Final

from tracex.core.errors import DomainError

INTERNAL_ERROR_STATUS: Final = 500
INTERNAL_ERROR_CODE: Final = "internal_error"

# Keyed by code, not by class: the code is what a client branches on, and several codes share one class
# (`Conflict` answers 409 for an absent report and for a duplicate account alike).
STATUS_BY_CODE: Final[dict[str, int]] = {
    "bad_request": 400,
    "malformed_request": 400,
    "invalid_cursor": 400,
    "invalid_reset_token": 400,
    "unauthenticated": 401,
    "forbidden": 403,
    "not_found": 404,
    "conflict": 409,
    "email_taken": 409,
    "username_taken": 409,
    "report_not_ready": 409,
    "no_report": 409,
    "gone": 410,
    "restore_window_closed": 410,
    "limit_exceeded": 413,
    "unprocessable": 422,
    "archive_rejected": 422,
    "github_access_revoked": 409,
    "github_permissions_not_read_only": 422,
    "github_repository_not_granted": 422,
    "github_ref_not_found": 422,
    "invalid_email": 422,
    "invalid_username": 422,
    "weak_password": 422,
    "quota_exceeded": 429,
    "not_implemented": 501,
    "unavailable": 503,
    "rate_limit_unavailable": 503,
    "report_integrity": 500,
    "report_storage_unsupported": 409,
    # The deployment's store refused access: nothing the caller sent is wrong, and retrying cannot fix a permission.
    "secret_store_denied": 500,
}


def status_for(exc: DomainError) -> int:
    """The status for a domain error, or 500 when its code is one the transport does not know."""
    return STATUS_BY_CODE.get(exc.code, INTERNAL_ERROR_STATUS)
