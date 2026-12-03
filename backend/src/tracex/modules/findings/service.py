"""The finding rows, and the only place they are written.

A finding is the durable identity of a weakness across runs: the same fingerprint in two runs is the same finding, and
that is what makes "new", "persisting" and "reopened" mean anything. An occurrence is one run's sighting of it, and its
evidence links are the observations that support it. Those three tables belong together, because a finding without an
occurrence has never been seen and an occurrence without evidence cannot be checked.

This module owns them so a second caller (a remediation stage, a purge, the report) can write or read the same rows
under the same rules instead of re-deriving them.

A candidate is what a check proposed and a validation decision is what the review made of it, so they are written
together: a candidate with no decision would be an unreviewed finding waiting to be published by accident. Risk
assessments and coverage stay with the review pipeline, because they are about how bad a finding is and what was
looked at, not about what the finding is.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, text

from tracex.modules.findings.identity import FP_VERSION

# Every evidence row a tool observation produces supports the occurrence it was clustered into. A later stage may add
# other relations (a model citing a rule's evidence, a person attaching a proof of fix); they are named, not positional.
SUPPORT_RELATION = "supports"

# A candidate's first piece of evidence is the one that made the check fire; the rest corroborate it. The order of the
# caller's evidence list is therefore meaningful, and it is the order the checks produced.
PRIMARY_ROLE = "primary"
SUPPORTING_ROLE = "supporting"


@dataclass(frozen=True)
class StoredOccurrence:
    """What the caller needs back: the finding, this run's occurrence of it, and how much evidence landed."""

    finding_id: Any
    occurrence_id: Any
    evidence_count: int


def record_occurrence(conn: Connection, *, project_id: Any, run_id: Any, scope_id: Any, weakness_id: str,
                      fingerprint: str, validation_state: str, evidence_ids: list[Any],
                      observation_state: str = "observed") -> StoredOccurrence:
    """Write the finding (or find the one this fingerprint already is), this run's occurrence, and its evidence links.

    The fingerprint is unique per project and version, so a second run of the same unchanged weakness updates the
    finding's timestamp instead of creating a second one. The caller's transaction decides when this becomes visible.
    """
    finding_id = conn.execute(
        text("INSERT INTO findings(project_id,fingerprint_version,fingerprint,weakness_id) VALUES (:p,:v,:f,:w) "
             "ON CONFLICT (project_id,fingerprint_version,fingerprint) DO UPDATE SET updated_at=now() RETURNING id"),
        {"p": project_id, "v": FP_VERSION, "f": fingerprint, "w": weakness_id}).scalar_one()
    occurrence_id = conn.execute(
        text("INSERT INTO finding_occurrences(project_id,finding_id,run_id,scope_id,validation_state,observation_state) "
             "VALUES (:p,:f,:r,:s,:v,:o) RETURNING id"),
        {"p": project_id, "f": finding_id, "r": run_id, "s": scope_id, "v": validation_state,
         "o": observation_state}).scalar_one()
    for evidence_id in evidence_ids:
        conn.execute(text("INSERT INTO finding_evidence(project_id,run_id,occurrence_id,evidence_id,relation) "
                          "VALUES (:p,:r,:o,:e,:rel)"),
                     {"p": project_id, "r": run_id, "o": occurrence_id, "e": evidence_id, "rel": SUPPORT_RELATION})
    stored = conn.execute(text("SELECT count(*) FROM finding_evidence WHERE occurrence_id=:o"),
                          {"o": occurrence_id}).scalar_one()
    return StoredOccurrence(finding_id=finding_id, occurrence_id=occurrence_id, evidence_count=stored)


@dataclass(frozen=True)
class StoredCandidate:
    """The candidate and the validation decision recorded with it."""

    candidate_id: Any


def record_candidate(conn: Connection, *, project_id: Any, run_id: Any, scope_id: Any, weakness_id: str,
                     evidence_ids: list[Any], status: str, candidate_rationale: str, decision_rationale: str,
                     policy_version: str, origin: str = "rule",
                     method: str = "deterministic_rule") -> StoredCandidate:
    """Write the candidate, its evidence links and the validation decision about it.

    ``status`` is the decision's own word - the caller decides what a candidate deserves, this module only records it -
    and it is written to both the candidate's disposition and the decision, so the two cannot disagree. ``origin`` names
    where the candidate came from (a rule today) and ``method`` how it was decided, because a later model-assisted
    decision has to be distinguishable from a deterministic one in the same table.
    """
    candidate_id = conn.execute(
        text("INSERT INTO candidates(project_id,run_id,scope_id,weakness_id,origin,rationale,disposition) "
             "VALUES (:p,:r,:s,:w,:o,:ra,:d) RETURNING id"),
        {"p": project_id, "r": run_id, "s": scope_id, "w": weakness_id, "o": origin, "ra": candidate_rationale,
         "d": status}).scalar_one()
    for position, evidence_id in enumerate(evidence_ids):
        conn.execute(text("INSERT INTO candidate_evidence(project_id,run_id,candidate_id,evidence_id,role) "
                          "VALUES (:p,:r,:c,:e,:role)"),
                     {"p": project_id, "r": run_id, "c": candidate_id, "e": evidence_id,
                      "role": PRIMARY_ROLE if position == 0 else SUPPORTING_ROLE})
    conn.execute(
        text("INSERT INTO validation_decisions(project_id,run_id,candidate_id,method,policy_version,status,rationale) "
             "VALUES (:p,:r,:c,:m,:v,:s,:ra)"),
        {"p": project_id, "r": run_id, "c": candidate_id, "m": method, "v": policy_version, "s": status,
         "ra": decision_rationale})
    return StoredCandidate(candidate_id=candidate_id)
