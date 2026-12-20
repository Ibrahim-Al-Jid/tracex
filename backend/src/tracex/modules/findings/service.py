"""The finding rows, and the only place they are written.

A finding is the durable identity of a weakness across runs: the same fingerprint in two runs is the same finding, and
that is what makes "new", "persisting" and "reopened" mean anything. An occurrence is one run's sighting of it, and its
evidence links are the observations that support it. Those three tables belong together, because a finding without an
occurrence has never been seen and an occurrence without evidence cannot be checked.

This module owns them so a second caller (a remediation stage, a purge, the report) can write or read the same rows
under the same rules instead of re-deriving them.

The reading side lives here too, so the list, one finding and the run's evidence are read under the same scoping rules
the writes use: a run is read through its project, and a finding through its run.

A candidate is what a check proposed and a validation decision is what the review made of it, so they are written
together: a candidate with no decision would be an unreviewed finding waiting to be published by accident. A risk
assessment is what the versioned policy made of the occurrence, written next to the occurrence it describes so a reader
finds a finding's severity in the same place as its identity. Coverage stays with the review pipeline: it is about what
was looked at, not about any one finding.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, bindparam, text

from tracex.core.errors import NotFound
from tracex.core.pagination import decode_cursor, paginate, ts_key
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
        # Nothing on the finding row changes when a later run sees it again: the state is the newest disposition and
        # the run's own record is the occurrence. DO NOTHING returns only the rows this statement inserted, so the
        # ones already there are read back in the same statement.
        tail = (" ON CONFLICT (project_id,fingerprint_version,fingerprint) DO NOTHING "
                "RETURNING id, fingerprint")
        # Only the generated placeholder names are interpolated; every value is a bind parameter.
        sql = head + values + tail  # noqa: S608 - placeholder-only SQL, every value is bound
        rows = conn.execute(text(sql), params).all()
        ids.update({row.fingerprint: row.id for row in rows})
        missing = [fingerprint for fingerprint, _ in chunk if fingerprint not in ids]
        if missing:
            existing = conn.execute(
                text("SELECT id, fingerprint FROM findings WHERE project_id=:p AND fingerprint_version=:v "
                     "AND fingerprint = ANY(CAST(:f AS text[]))"),
                {"p": project_id, "v": FP_VERSION, "f": missing}).all()
            ids.update({row.fingerprint: row.id for row in existing})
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


def add_evidence(conn: Connection, *, project_id: Any, run_id: Any, scope_id: Any, artifact_version_id: Any,
                 locator: dict[str, Any], content_digest: str, provenance: dict[str, Any], source_kind: str) -> Any:
    """Store one piece of evidence for a finding and return its id.

    Evidence is the findings feature's: it is read back by the evidence route, paged with the finding it belongs to,
    and its provenance names the observation it proves. The publish stage writes it through this function rather than
    with its own statement.
    """
    return conn.execute(
        text("INSERT INTO evidence(project_id,run_id,scope_id,artifact_version_id,locator,content_digest,"
             "provenance,source_kind) VALUES (:p,:r,:s,:a,CAST(:loc AS jsonb),:d,CAST(:pv AS jsonb),"
             ":sk) RETURNING id"),
        {"p": project_id, "r": run_id, "s": scope_id, "a": artifact_version_id, "loc": json.dumps(locator),
         "d": content_digest, "sk": source_kind, "pv": json.dumps(provenance)},
    ).scalar_one()


#: What an evidence row's relation to the observation it was made from means: the tool said this, the evidence is that.
PROVES_RELATION = "proves"


def link_evidence(conn: Connection, *, project_id: Any, run_id: Any, observation_id: Any, evidence_id: Any,
                  relation: str = PROVES_RELATION) -> None:
    """Record which observation a piece of evidence was made from.

    The report body carries the link for the review that produced it; this row is what makes it answerable across
    reviews, which is what a disputed finding needs: given an observation, which published evidence came from it.
    """
    conn.execute(
        text("INSERT INTO evidence_links(project_id,run_id,observation_id,evidence_id,relation) "
             "VALUES (:p,:r,:o,:e,:rel) ON CONFLICT DO NOTHING"),
        {"p": project_id, "r": run_id, "o": observation_id, "e": evidence_id, "rel": relation},
    )


def record_candidate(conn: Connection, *, project_id: Any, run_id: Any, scope_id: Any, weakness_id: str,
                     evidence_ids: list[Any], status: str, candidate_rationale: str, decision_rationale: str,
                     policy_version: str, origin: str = "rule", method: str = "deterministic_rule",
                     decisions: Sequence[Any] | None = None) -> StoredCandidate:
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
    if decisions is None:
        conn.execute(
            text("INSERT INTO validation_decisions(project_id,run_id,candidate_id,method,policy_version,status,rationale) "
                 "VALUES (:p,:r,:c,:m,:v,:s,:ra)"),
            {"p": project_id, "r": run_id, "c": candidate_id, "m": method, "v": policy_version, "s": status,
             "ra": decision_rationale})
    for d in decisions or ():
        # A decision from the validation policy carries its evidence level, predicates and contradictions with it; the
        # earlier one (a reviewer's first word) is written before the final one, in the order given.
        conn.execute(
            text("INSERT INTO validation_decisions(project_id,run_id,candidate_id,method,policy_version,status,rationale,"
                 "evidence_level,predicate_results,contradictions) VALUES (:p,:r,:c,:m,:v,:s,:ra,:l,CAST(:pr AS jsonb),"
                 "CAST(:co AS jsonb))"),
            {"p": project_id, "r": run_id, "c": candidate_id, "m": d.method, "v": d.policy_version, "s": d.state,
             "ra": d.rationale, "l": d.level, "pr": json.dumps(d.predicate_json()),
             "co": json.dumps(list(d.contradictions))})
    return StoredCandidate(candidate_id=candidate_id)


def record_risk_assessment(conn: Connection, *, project_id: Any, occurrence_id: Any, policy_version: str,
                           severity: str, confidence: Any, priority: str, rationale: str,
                           exposure: str | None = None, criticality: str | None = None) -> None:
    """Record the assessment the versioned policy made of one occurrence.

    The judgement is not made here: ``deterministic/adjudicate/risk.py`` decides severity, confidence and priority from the
    reviewed weakness, the evidence count, the exploit signals and the asset declaration, and this writes the result
    next to the occurrence. ``policy_version`` is stored with it, because a severity without the policy that produced it
    cannot be re-read. ``exposure`` and ``criticality`` are the asset declaration the policy read, kept so a later change
    to the asset does not rewrite the reasoning of a stored assessment (ADR-036); they are null for policy 2 rows.
    """
    conn.execute(
        text("INSERT INTO risk_assessments(project_id,occurrence_id,policy_version,severity,confidence,priority,rationale,"
             "exposure,asset_criticality) VALUES (:p,:o,:v,:s,:c,:pr,:ra,:e,:ac)"),
        {"p": project_id, "o": occurrence_id, "v": policy_version, "s": severity, "c": confidence, "pr": priority,
         "ra": rationale, "e": exposure, "ac": criticality})


@dataclass(frozen=True)
class Evidence:
    """One observation, as a list of them shows it: a locator and a digest. The snippet lives in the report body."""

    evidence_id: Any
    locator: str
    content_digest: str
    source_kind: str


@dataclass(frozen=True)
class Finding:
    """One run's sighting of a finding, with the evidence that supports it and the assessment made of it."""

    finding_id: Any
    occurrence_id: Any
    weakness_id: str
    validation_state: str
    observation_state: str
    severity: str
    priority: str
    confidence: Any
    score: float | None
    evidence: list[Evidence]


def _occurrences(conn: Connection, *, project_id: Any, run_id: Any, after: list[str] | None = None,
                 fetch: int | None = None, finding_id: Any = None) -> list[Finding]:
    """Findings of one run in (weakness, finding, occurrence) order; ``after`` and ``fetch`` page it (keyset).

    ``finding_id`` narrows the query to one finding's occurrences, so a single-finding read costs the same whether the
    run has one finding or ten thousand, instead of reading the whole run and filtering in Python. The evidence of the
    whole page is one query too: a page of two hundred findings used to run two hundred evidence queries.
    """
    occ = conn.execute(
        text("SELECT o.id AS occ_id, f.id AS finding_id, f.weakness_id, o.validation_state, o.observation_state, "
             "r.severity, r.priority, r.confidence, r.score FROM finding_occurrences o "
             "JOIN findings f ON f.project_id=o.project_id AND f.id=o.finding_id "
             # One assessment per occurrence, the newest: the unique key is (occurrence_id, policy_version), so a second
             # policy version re-assessing a stored occurrence is legal and a plain join would then return the finding
             # twice with whichever severity the planner reached first, and the keyset cursor could repeat or skip a row
             # (IMP-53, UNC-07). Nothing writes a second assessment today; this makes the read hold when one does.
             "LEFT JOIN LATERAL (SELECT x.severity, x.priority, x.confidence, x.score FROM risk_assessments x "
             "WHERE x.project_id=o.project_id AND x.occurrence_id=o.id "
             "ORDER BY x.created_at DESC, x.seq DESC LIMIT 1) r ON true "
             "WHERE o.project_id=:p AND o.run_id=:r "
             "AND (CAST(:w AS text) IS NULL OR (f.weakness_id, f.id, o.id) > (CAST(:w AS text), CAST(:f AS uuid), CAST(:o AS uuid))) "
             "AND (CAST(:fid AS uuid) IS NULL OR o.finding_id = CAST(:fid AS uuid)) "
             "ORDER BY f.weakness_id, f.id, o.id LIMIT CAST(:l AS bigint)"),
        {"p": project_id, "r": run_id, "l": fetch, "w": after[0] if after else None,
         "f": after[1] if after else None, "o": after[2] if after else None, "fid": finding_id}).all()
    if not occ:
        return []
    # One query for the page's evidence, grouped by occurrence: reading it per occurrence made the list cost grow with
    # the page, which is the defect #40 fixed for a single finding, applied to the list.
    evidence = conn.execute(
        text("SELECT fe.occurrence_id, e.id, e.locator, e.content_digest, e.source_kind FROM finding_evidence fe "
             "JOIN evidence e ON e.project_id=fe.project_id AND e.run_id=fe.run_id AND e.id=fe.evidence_id "
             "WHERE fe.project_id=:p AND fe.occurrence_id IN :ids ORDER BY fe.occurrence_id, e.id")
        .bindparams(bindparam("ids", expanding=True)),
        {"p": project_id, "ids": [o.occ_id for o in occ]}).all()
    by_occurrence: dict[Any, list[Evidence]] = {}
    for e in evidence:
        by_occurrence.setdefault(e.occurrence_id, []).append(
            Evidence(evidence_id=e.id, locator=e.locator, content_digest=e.content_digest, source_kind=e.source_kind))
    return [Finding(finding_id=o.finding_id, occurrence_id=o.occ_id, weakness_id=o.weakness_id,
                    validation_state=o.validation_state, observation_state=o.observation_state,
                    severity=o.severity or "unassessed", priority=o.priority or "triage",
                    confidence=o.confidence, score=float(o.score) if o.score is not None else None,
                    evidence=by_occurrence.get(o.occ_id, [])) for o in occ]


def page(conn: Connection, *, project_id: Any, run_id: Any, size: int, cursor: str | None, secret: bytes
         ) -> tuple[list[Finding], str | None]:
    """One page of a run's findings, in (weakness, finding, occurrence) order, with the cursor that continues it."""
    scope = f"findings:{project_id}:{run_id}"
    after = decode_cursor(secret, scope, cursor, 3) if cursor else None
    rows = _occurrences(conn, project_id=project_id, run_id=run_id, after=after, fetch=size + 1)
    found = paginate(rows, size, secret, scope,
                     lambda f: [f.weakness_id, str(f.finding_id), str(f.occurrence_id)])
    return list(found.rows), found.next_cursor


def find(conn: Connection, *, project_id: Any, run_id: Any, finding_id: Any) -> Finding:
    """One finding of one run, read without touching the run's other findings.

    One row, not the finding's whole history: a finding seen by many runs has one occurrence per run, and this read took
    all of them with their evidence and returned the first. The docstring's promise that a single-finding read costs the
    same whatever the run holds was true of the run's other findings and not of this finding's own past (IMP-28).
    """
    for f in _occurrences(conn, project_id=project_id, run_id=run_id, finding_id=finding_id, fetch=1):
        return f
    raise NotFound()


def page_evidence(conn: Connection, *, project_id: Any, run_id: Any, size: int, cursor: str | None, secret: bytes
                  ) -> tuple[list[Evidence], str | None]:
    """One page of the run's evidence, oldest first, with the cursor that continues it."""
    scope = f"evidence:{project_id}:{run_id}"
    after = decode_cursor(secret, scope, cursor, 2) if cursor else None
    rows = conn.execute(
        text("SELECT id,locator,content_digest,source_kind,created_at FROM evidence WHERE project_id=:p AND run_id=:r "
             "AND (CAST(:ts AS timestamptz) IS NULL OR (created_at, id) > (CAST(:ts AS timestamptz), CAST(:id AS uuid))) "
             "ORDER BY created_at,id LIMIT :l"),
        {"p": project_id, "r": run_id, "l": size + 1, "ts": after[0] if after else None,
         "id": after[1] if after else None}).all()
    found = paginate(rows, size, secret, scope, lambda r: [ts_key(r.created_at), str(r.id)])
    return [Evidence(evidence_id=r.id, locator=r.locator, content_digest=r.content_digest, source_kind=r.source_kind)
            for r in found.rows], found.next_cursor
