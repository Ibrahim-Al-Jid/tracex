"""The finding rows, and the only place they are written.

A finding is the durable identity of a weakness across runs: the same fingerprint in two runs is the same finding, and
that is what makes "new", "persisting" and "reopened" mean anything. An occurrence is one run's sighting of it, and its
evidence links are the observations that support it. Those three tables belong together, because a finding without an
occurrence has never been seen and an occurrence without evidence cannot be checked.

This module owns them so a second caller (a remediation stage, a purge, the report) can write or read the same rows
under the same rules instead of re-deriving them.

A candidate is what a check proposed and a validation decision is what the review made of it, so they are written
together: a candidate with no decision would be an unreviewed finding waiting to be published by accident. A risk
assessment is what the versioned policy made of the occurrence, written next to the occurrence it describes so a reader
finds a finding's severity in the same place as its identity. Coverage stays with the review pipeline: it is about what
was looked at, not about any one finding.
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

# Two bind parameters per fingerprint, so a chunk stays far below the protocol's parameter limit while still being
# one round trip for a whole run's worth of findings.
FINDINGS_PER_STATEMENT = 500


@dataclass(frozen=True)
class StoredOccurrence:
    """What the caller needs back: the finding, this run's occurrence of it, and how much evidence landed."""

    finding_id: Any
    occurrence_id: Any
    evidence_count: int


def upsert_findings(conn: Connection, project_id: Any, wanted: dict[str, str]) -> dict[str, Any]:
    """Resolve the finding row for every fingerprint (mapped to its weakness) in as few statements as the size allows.

    Publishing used to upsert one finding per cluster inside the loop, so a run with a thousand findings made a
    thousand round trips for one question. The run's fingerprints are known before the loop, so they are upserted
    together: one statement per ``FINDINGS_PER_STATEMENT`` fingerprints, whatever the run holds.
    """
    ids: dict[str, Any] = {}
    items = list(wanted.items())
    for start in range(0, len(items), FINDINGS_PER_STATEMENT):
        chunk = items[start:start + FINDINGS_PER_STATEMENT]
        values = ",".join(f"(:p,:v,:f{i},:w{i})" for i in range(len(chunk)))
        params: dict[str, Any] = {"p": project_id, "v": FP_VERSION}
        for i, (fingerprint, weakness_id) in enumerate(chunk):
            params[f"f{i}"] = fingerprint
            params[f"w{i}"] = weakness_id
        head = "INSERT INTO findings(project_id,fingerprint_version,fingerprint,weakness_id) VALUES "
        tail = (" ON CONFLICT (project_id,fingerprint_version,fingerprint) DO UPDATE SET updated_at=now() "
                "RETURNING id, fingerprint")
        # Only the generated placeholder names are interpolated; every value is a bind parameter.
        sql = head + values + tail  # noqa: S608 - placeholder-only SQL, every value is bound
        rows = conn.execute(text(sql), params).all()
        ids.update({row.fingerprint: row.id for row in rows})
    return ids


def record_occurrence(conn: Connection, *, project_id: Any, run_id: Any, scope_id: Any, weakness_id: str,
                      fingerprint: str, validation_state: str, evidence_ids: list[Any],
                      observation_state: str = "observed", finding_id: Any = None) -> StoredOccurrence:
    """Write the finding (or find the one this fingerprint already is), this run's occurrence, and its evidence links.

    The fingerprint is unique per project and version, so a second run of the same unchanged weakness updates the
    finding's timestamp instead of creating a second one. A caller that already resolved the finding for this run's
    fingerprints with :func:`upsert_findings` passes its id and skips the per-finding upsert. The caller's transaction
    decides when this becomes visible.
    """
    if finding_id is None:
        finding_id = upsert_findings(conn, project_id, {fingerprint: weakness_id})[fingerprint]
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


def record_risk_assessment(conn: Connection, *, project_id: Any, occurrence_id: Any, policy_version: str,
                           severity: str, confidence: Any, priority: str, rationale: str) -> None:
    """Record the assessment the versioned policy made of one occurrence.

    The judgement is not made here: ``modules/risk/policy.py`` decides severity, confidence and priority from the
    reviewed weakness, the evidence count and the exploit signals, and this writes the result next to the occurrence.
    ``policy_version`` is stored with it, because a severity without the policy that produced it cannot be re-read.
    """
    conn.execute(
        text("INSERT INTO risk_assessments(project_id,occurrence_id,policy_version,severity,confidence,priority,rationale) "
             "VALUES (:p,:o,:v,:s,:c,:pr,:ra)"),
        {"p": project_id, "o": occurrence_id, "v": policy_version, "s": severity, "c": confidence, "pr": priority,
         "ra": rationale})
