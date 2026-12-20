"""The stages of one review, one module each, and the name every failure is reported under.

``run.py`` claims a job, moves the stage rows and hands each stage its work; the modules here do the work of one stage and
return what it produced. The stage ids and every write to ``stage_runs`` stay in :mod:`tracex.modules.reviews.stages`, so a stage
module never spells a stage as a string literal and never writes a row of its own.

``failure_reason`` lives here rather than in the driver because the static stage and the driver both turn an exception
into the reason code a run reports, and it has to be the same mapping for both: one place decides what a failure is
called. Only allowlisted codes come out, and exception text never does.
"""

from __future__ import annotations

from sqlalchemy.exc import IntegrityError

from tracex.core.constraints import unique_violation
from tracex.modules.ingestion.validators.archive import ArchiveRejected
from tracex.modules.reviews import status as pub

ORDINAL_CONSTRAINT = "uq_reports_project_date_ordinal"


def failure_reason(exc: BaseException) -> str:
    """Public reason code for an exception. Only allowlisted codes come out; exception text never does."""
    if isinstance(exc, ArchiveRejected):
        return "archive_rejected"
    if isinstance(exc, IntegrityError) and unique_violation(exc) == ORDINAL_CONSTRAINT:
        return "ordinal_conflict"
    return pub.reason_code(getattr(exc, "status", None) or getattr(exc, "code", None))
