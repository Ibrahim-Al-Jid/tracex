"""The public shape of a finding: what a reader is told, and what it is deliberately not told.

Every answer carries a locator and a digest. The code a finding points at is in the report body, not here, so an API
response cannot become a way to read source a caller was not shown.

It lives with the findings it projects rather than in the route, for the same reason the report body does: two callers
already read it - the findings API and the evidence explorer - and a shape that two answers share is not one route's
private business.
"""

from __future__ import annotations

from typing import Any

from tracex.modules.findings.dispositions import Disposition
from tracex.modules.findings.service import Finding


def finding_view(f: Finding, disposition: Disposition | None = None) -> dict[str, Any]:
    """One finding as the API answers it: identifiers, states, scores, and its evidence by locator and digest."""
    return {
        "finding_id": str(f.finding_id), "occurrence_id": str(f.occurrence_id), "weakness_id": f.weakness_id,
        "validation_state": f.validation_state, "observation_state": f.observation_state,
        "severity": f.severity, "priority": f.priority, "confidence": f.confidence, "score": f.score,
        "evidence": [{"id": str(e.evidence_id), "locator": e.locator, "content_digest": e.content_digest,
                      "source_kind": e.source_kind} for e in f.evidence],
        "disposition": None if disposition is None else {
            "state": disposition.state, "reason": disposition.reason,
            "expires_at": disposition.expires_at.isoformat() if disposition.expires_at else None,
            "cause": disposition.cause, "at": disposition.at.isoformat(),
        },
    }
