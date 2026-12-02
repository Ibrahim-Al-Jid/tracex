"""Rule-based risk policy (Blueprint 05 priority policy). Deterministic, versioned, no model input.

Severity comes from the reviewed weakness record (`default_severity`), because no CVSS vector or exposure data
exists in R1. Confidence comes from the validation state and the stored evidence, not from a count of runs.
Priority follows the Blueprint table. Unknown inputs never lower a priority: they give `unassessed` and `triage`.
Not implemented here (no data source yet): KEV/EPSS escalation, exposed-asset escalation, owner override.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

POLICY_VERSION = "risk-policy-1"
SEVERITIES = ("none", "low", "medium", "high", "critical")
PRIORITY_BY_SEVERITY = {"critical": "P0", "high": "P1", "medium": "P2", "low": "P3", "none": "P3"}


@dataclass(frozen=True)
class Risk:
    severity: str
    confidence: str
    priority: str
    rationale: str


def assess(weakness: dict[str, Any] | None, validation_state: str, evidence_count: int) -> Risk:
    raw = (weakness or {}).get("default_severity")
    severity = raw if raw in SEVERITIES else "unassessed"
    if validation_state == "validated" and evidence_count >= 1:
        confidence = "high"
    elif validation_state == "validated":
        confidence = "low"  # validated without stored evidence is not a claim this policy will make
    else:
        confidence = "low"
    if validation_state == "rejected":
        priority = "excluded"
    elif validation_state in ("needs_review", "candidate") or severity == "unassessed":
        priority = "triage"
    else:
        priority = PRIORITY_BY_SEVERITY[severity]
    why = f"{POLICY_VERSION}: severity {severity} from the weakness record" if severity != "unassessed" else \
        f"{POLICY_VERSION}: no reviewed severity for this weakness"
    why += f"; {validation_state} with {evidence_count} stored evidence item(s)"
    return Risk(severity, confidence, priority, why)
