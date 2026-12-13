"""The domain errors carry a code; the API decides the status. These tests hold that line.

If a status ever creeps back onto a domain error, or a code is raised that the transport never mapped, a client sees
a status nobody chose. Both are cheap to catch here and expensive to catch in a review.
"""

from __future__ import annotations

from tracex.api.errors import INTERNAL_ERROR_STATUS, STATUS_BY_CODE, status_for
from tracex.core.errors import (
    Conflict,
    DomainError,
    Forbidden,
    Gone,
    Malformed,
    NotFound,
    NotImplementedYet,
    PayloadTooLarge,
    QuotaExceeded,
    Unauthenticated,
    Unavailable,
    Unprocessable,
)

# Codes raised with an explicit ``code=`` somewhere in the code base. They are not class attributes, so a test that
# only walked the classes would miss them; a new one has to be added here and to the mapping.
RAISED_CODES = (
    "invalid_cursor",
    "invalid_reset_token",
    "email_taken",
    "report_not_ready",
    "no_report",
    "restore_window_closed",
    "invalid_email",
    "weak_password",
    "rate_limit_unavailable",
    "report_integrity",
    "report_storage_unsupported",
    "archive_rejected",
)


def _subclasses(cls: type[DomainError]) -> list[type[DomainError]]:
    found: list[type[DomainError]] = []
    for sub in cls.__subclasses__():
        found.append(sub)
        found.extend(_subclasses(sub))
    return found


def test_no_domain_error_carries_an_http_status() -> None:
    for cls in [DomainError, *_subclasses(DomainError)]:
        assert not hasattr(cls, "status_code"), f"{cls.__name__} carries an HTTP status; it belongs in api/errors.py"


def test_every_domain_code_has_a_status() -> None:
    for cls in [DomainError, *_subclasses(DomainError)]:
        assert cls.code in STATUS_BY_CODE, f"{cls.__name__} raises {cls.code!r}, which the API does not map"
    for code in RAISED_CODES:
        assert code in STATUS_BY_CODE, f"{code!r} is raised somewhere and not mapped"


def test_an_unmapped_code_answers_500_instead_of_a_guessed_status() -> None:
    assert status_for(DomainError("x", code="a_code_nobody_mapped")) == INTERNAL_ERROR_STATUS


def test_the_mapping_keeps_the_statuses_clients_already_depend_on() -> None:
    assert status_for(Malformed()) == 400
    assert status_for(Unauthenticated()) == 401
    assert status_for(Forbidden()) == 403
    assert status_for(NotFound()) == 404
    assert status_for(Conflict()) == 409
    assert status_for(Gone()) == 410
    assert status_for(PayloadTooLarge()) == 413
    assert status_for(Unprocessable()) == 422
    assert status_for(QuotaExceeded()) == 429
    assert status_for(NotImplementedYet()) == 501
    assert status_for(Unavailable()) == 503
    # A code with an explicit status of its own: the stored report no longer matches its digest.
    assert status_for(Conflict("x", code="report_integrity")) == 500
