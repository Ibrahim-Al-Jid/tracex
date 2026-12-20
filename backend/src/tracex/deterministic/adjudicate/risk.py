"""Rule-based risk policy (Blueprint 05 priority policy). Deterministic, versioned, no model input.

Severity comes from the reviewed weakness record (`default_severity`), because no CVSS vector is produced in R1.
Confidence comes from the validation state and the stored evidence, not from a count of runs. Priority follows the
Blueprint table. Unknown inputs never lower a priority: they give `unassessed` and `triage`. Policy 2 adds two inputs,
both explicit and both recorded in the rationale:
  * exploit signals from the pinned snapshot (CISA KEV, FIRST EPSS). They only raise a priority, never lower it:
    KEV listed gives P0, EPSS at or above 0.5 gives at least P1, at or above 0.1 gives at least P2. A rejected finding is
    not escalated. No signal means unknown and changes nothing.
  * an owner override: a person with the owner role sets the priority of one finding and gives a reason. It replaces the
    computed priority, keeps the computed one in the rationale, and never changes severity or confidence.
Policy 3 adds exposure escalation (Blueprint 05: "escalate one band for validated findings with confirmed exposed
critical asset or matching KEV"), with the one input the Blueprint allows and R1 can ground:
  * the asset's declared exposure and business criticality. Nothing in a repository proves internet reachability, so code
    cannot confirm exposure and does not try: the owner declares it on the asset (`unknown`, `internal` or `internet`) and
    the criticality (`unknown`, `low`, `medium`, `high` or `critical`). Only a validated finding with at least one stored
    evidence item, on an asset declared `internet` and `critical`, moves, and it moves exactly one band.
    Unknown exposure, unknown criticality or a
    `needs_review` finding changes nothing, and nothing is ever downgraded: unknown reachability is not a reason to lower
    a priority.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from tracex.modules.risk.signals import Signal

POLICY_VERSION = "risk-policy-3"
EPSS_P1 = 0.5
EPSS_P2 = 0.1
PRIORITY_ORDER = ("triage", "P3", "P2", "P1", "P0")  # weakest first
BANDS = ("P3", "P2", "P1", "P0")  # the four bands exposure escalation moves between
OVERRIDE_PRIORITIES = ("P0", "P1", "P2", "P3", "excluded")
SEVERITIES = ("none", "low", "medium", "high", "critical")
PRIORITY_BY_SEVERITY = {"critical": "P0", "high": "P1", "medium": "P2", "low": "P3", "none": "P3"}
EXPOSURES = ("unknown", "internal", "internet")
CRITICALITIES = ("unknown", "low", "medium", "high", "critical")
#: The declaration that escalates: an asset the owner says is reachable from the internet and business-critical.
ESCALATING_EXPOSURE = "internet"
ESCALATING_CRITICALITY = "critical"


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


def _one_band(current: str) -> str:
    """One step stronger, and no further: P0 is already the top band and stays there."""
    return BANDS[min(BANDS.index(current) + 1, len(BANDS) - 1)] if current in BANDS else current


def assess(weakness: dict[str, Any] | None, validation_state: str, evidence_count: int,
           signal: Signal | None = None, override: Override | None = None,
           exposure: str = "unknown", criticality: str = "unknown") -> Risk:
    """The priority of one occurrence. `exposure` and `criticality` are the asset's declaration, defaulting to unknown."""
    raw = (weakness or {}).get("default_severity")
    severity = raw if raw in SEVERITIES else "unassessed"
    # High needs a validated finding with at least one stored evidence item. Everything else is low, including a
    # validated finding with nothing behind it: that is not a claim this policy will make (IMP-54).
    confidence = "high" if validation_state == "validated" and evidence_count >= 1 else "low"
    if validation_state == "rejected":
        priority = "excluded"
    elif validation_state in ("needs_review", "candidate") or severity == "unassessed":
        priority = "triage"
    else:
        priority = PRIORITY_BY_SEVERITY[severity]
    why = f"{POLICY_VERSION}: severity {severity} from the weakness record" if severity != "unassessed" else \
        f"{POLICY_VERSION}: no reviewed severity for this weakness"
    why += f"; {validation_state} with {evidence_count} stored evidence item(s)"
    why += f"; asset declared exposure {exposure}, criticality {criticality}"
    if priority == "excluded":
        why += "; rejected findings are not escalated"
    elif priority not in BANDS:
        why += f"; exposure escalation needs a validated finding, so {priority} is not escalated"
    elif validation_state != "validated":
        why += f"; exposure escalation needs a validated finding, so {validation_state} is not escalated"
    elif evidence_count < 1:
        why += "; exposure escalation needs a validated finding with stored evidence, and this one has no stored " \
               "evidence, so nothing is escalated"
    elif exposure == ESCALATING_EXPOSURE and criticality == ESCALATING_CRITICALITY:
        raised = _one_band(priority)
        why += f"; escalated one band from {priority} to {raised}: the owner declared this asset internet-exposed and " \
               f"business-critical"
        priority = raised
    elif exposure == "unknown" or criticality == "unknown":
        why += "; exposure or criticality is not declared, so nothing is escalated"
    else:
        why += f"; declared exposure {exposure} with criticality {criticality} does not meet the escalation rule " \
               f"({ESCALATING_EXPOSURE} and {ESCALATING_CRITICALITY})"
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
