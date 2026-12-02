"""Rule-based risk policy (Blueprint 05 priority policy). Deterministic, versioned, no model input.

Severity comes from the reviewed weakness record (`default_severity`), because no CVSS vector or exposure data
exists in R1. Confidence comes from the validation state and the stored evidence, not from a count of runs.
Priority follows the Blueprint table. Unknown inputs never lower a priority: they give `unassessed` and `triage`.
Policy 2 adds two inputs, both explicit and both recorded in the rationale:
  * exploit signals from the pinned snapshot (CISA KEV, FIRST EPSS). They only raise a priority, never lower it:
    KEV listed gives P0, EPSS at or above 0.5 gives at least P1, at or above 0.1 gives at least P2. A rejected finding is
    not escalated. No signal means unknown and changes nothing.
  * an owner override: a person with the owner role sets the priority of one finding and gives a reason. It replaces the
    computed priority, keeps the computed one in the rationale, and never changes severity or confidence.
Not implemented (no data source): exposed-asset escalation.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from tracex.modules.risk.signals import Signal

POLICY_VERSION = "risk-policy-2"
EPSS_P1 = 0.5
EPSS_P2 = 0.1
PRIORITY_ORDER = ("triage", "P3", "P2", "P1", "P0")  # weakest first
OVERRIDE_PRIORITIES = ("P0", "P1", "P2", "P3", "excluded")
SEVERITIES = ("none", "low", "medium", "high", "critical")
PRIORITY_BY_SEVERITY = {"critical": "P0", "high": "P1", "medium": "P2", "low": "P3", "none": "P3"}


@dataclass(frozen=True)
class Risk:
    severity: str
    confidence: str
    priority: str
    rationale: str


@dataclass(frozen=True)
class Override:
    priority: str
    reason: str


def _at_least(current: str, floor: str) -> str:
    if current in PRIORITY_ORDER and PRIORITY_ORDER.index(current) >= PRIORITY_ORDER.index(floor):
        return current
    return floor


def assess(weakness: dict[str, Any] | None, validation_state: str, evidence_count: int,
           signal: Signal | None = None, override: Override | None = None) -> Risk:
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
    if signal is not None and priority != "excluded":
        floor, label = None, ""
        if signal.kev:
            floor, label = "P0", f"{', '.join(signal.cves)} is in the CISA KEV catalog"
        elif signal.epss is not None and signal.epss >= EPSS_P1:
            floor, label = "P1", f"EPSS {signal.epss:.2f} for {signal.cves[0]} is at or above {EPSS_P1}"
        elif signal.epss is not None and signal.epss >= EPSS_P2:
            floor, label = "P2", f"EPSS {signal.epss:.2f} for {signal.cves[0]} is at or above {EPSS_P2}"
        if floor is not None:
            raised = _at_least(priority, floor)
            if raised != priority:
                why += f"; raised from {priority} to {raised}: {label} ({signal.source})"
                priority = raised
            else:
                why += f"; exploit signal ({label}) does not change {priority}"
        else:
            why += f"; exploit signals checked ({signal.source}), none above the escalation thresholds"
    if override is not None:
        if override.priority not in OVERRIDE_PRIORITIES:
            raise ValueError(f"override priority {override.priority!r} is not allowed")
        why += f"; owner override from {priority} to {override.priority}: {override.reason}"
        priority = override.priority
    return Risk(severity, confidence, priority, why)
