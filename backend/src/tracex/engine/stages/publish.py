"""Stage ``report``: write the run's rows and its report in one transaction, and end the run.

Publication is the one transaction that runs long by design - one statement per finding - and it is also the last place a
cancel or a lost claim is checked, so a run that ends here ends with a report or with nothing. Every number in the body
comes from rows this transaction just wrote: the coverage records, the risk assessments and the code blocks read from the
snapshot the scan ran on.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, Engine, text

from tracex.deterministic.adjudicate.risk import POLICY_VERSION as POLICY_VERSION_RISK
from tracex.deterministic.adjudicate.risk import assess
from tracex.deterministic.catalog import Registry
from tracex.deterministic.plan import ScanPlan
from tracex.engine import state
from tracex.engine.stages.validation import Analysis
from tracex.infrastructure.database.session import PUBLISH_STATEMENT_TIMEOUT_MS, widen_statement_timeout
from tracex.infrastructure.jobs import leases
from tracex.infrastructure.render.pdf.document import names_a_run_check
from tracex.infrastructure.storage.objects import ObjectDigestMismatch, ObjectStore, ObjectStoreError
from tracex.modules.assets import service as assets
from tracex.modules.code_intelligence.model import CodeIndex
from tracex.modules.code_intelligence.persist import persist_files
from tracex.modules.findings import dispositions, lifecycle, service
from tracex.modules.inventory import service as inventory
from tracex.modules.model_connections import selection as connection_selection
from tracex.modules.projects import service as projects
from tracex.modules.reviews import projection, report, runs
from tracex.modules.reviews import stages as stage_rows
from tracex.modules.reviews.coverage import (
    IncompleteReporting,
    UnverifiedLink,
    compute_coverage,
    coverage_rows,
    is_link_row,
    mark_unreported,
    measured_gaps,
    penalise_unreported,
)
from tracex.modules.reviews.snippets import attach_snippets
from tracex.modules.risk import overrides as risk_overrides
from tracex.modules.risk import signals as risk_signals

REPORT_SCHEMA = projection.REPORT_SCHEMA  # the body itself is built in projection.py; this names it here

#: The two writes only the driver makes, handed in so this module needs no import of the driver it runs under: moving a
#: stage row, and ending the run's own row.
StageMove = Callable[[Connection, leases.ClaimedJob, str, str, datetime, str | None], None]
RunState = Callable[..., None]

def check_state_counts(coverage_records: list[dict[str, Any]]) -> dict[str, int]:
    """How many coverage rows each state holds, counted over the rows that are checks.

    A link's row is not a check (ADR-057, H-2): it stays in the records the report carries, where its reason is read,
    and it is left out here so ``checks_by_state`` never counts a link as a check that did not run.
    """
    counts: dict[str, int] = {}
    for rec in coverage_records:
        if is_link_row(rec["check_id"]):
            continue
        counts[rec["state"]] = counts.get(rec["state"], 0) + 1
    return counts


#: The reason a stored link's coverage row carries, by the state its last verification left it in (ADR-057).
#: `unverified` is a link nobody has confirmed and `mismatch` is one that was checked and did not hold. A state this map
#: does not name raises instead of taking a default: a default would tell a reader the link was never checked when the
#: row says it was checked and disagreed, or the reverse, and both are worse than a publish that fails loudly. The other
#: two codes in the vocabulary, `target_missing` and `target_superseded`, are refusals of a request (422, ADR-057) and
#: never a state a stored link holds, so they have no entry here.
LINK_STATE_REASONS: dict[str, str] = {
    "unverified": "link.declared_unchecked",
    "mismatch": "link.digest_mismatch",
}


def link_reason(link_state: str) -> str:
    """The coverage reason a stored link's state maps to. An unmapped state is a bug, never a default."""
    try:
        return LINK_STATE_REASONS[link_state]
    except KeyError:
        raise ValueError(f"artifact_links.state {link_state!r} has no coverage reason") from None


def _unverified_links(c: Connection, project_id: Any, scope_id: Any) -> list[UnverifiedLink]:
    """The links this run's scope holds and could not confirm: one read, taken as the run's snapshot.

    `scope_artifacts` is the membership source, and it is read without a role: a version is in this scope when the scope
    recorded it, whatever it was recorded as, so a declared contract version and the source it describes are both
    members. Both ends have to be in this scope, which is the attachment dependency and not a defect - a link with a
    side the run did not analyse is a statement about artifacts outside this review, so there is nothing for this run
    to have failed to confirm (ADR-057). A link stored in another project is not read at all.

    The read happens inside the transaction that writes the rows, before the coverage records are computed, so the rows
    and the report body are one answer: a verdict that changes after this point belongs to the next run, not to half of
    this one.
    """
    rows = c.execute(text(
        "SELECT al.left_artifact_version_id, al.right_artifact_version_id, al.state "
        "FROM artifact_links al "
        "WHERE al.project_id = :p AND al.state <> 'verified' "
        "AND al.left_artifact_version_id IN (SELECT artifact_version_id FROM scope_artifacts WHERE scope_id = :s) "
        "AND al.right_artifact_version_id IN (SELECT artifact_version_id FROM scope_artifacts WHERE scope_id = :s) "
        "ORDER BY al.left_artifact_version_id, al.right_artifact_version_id"), {"p": project_id, "s": scope_id})
    return [UnverifiedLink(left, right, link_reason(link_state)) for left, right, link_state in rows]


def check_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The rows that are a check's: what the plain insert writes, and nothing else."""
    return [row for row in rows if not is_link_row(row["check_id"])]


def link_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The rows that are a link's: what the link statement writes, and nothing else.

    Splitting the two here rather than inside one loop is what keeps a link one row: the check loop cannot see a link's
    row, so it cannot write one, and the link statement cannot see a check's.
    """
    return [row for row in rows if is_link_row(row["check_id"])]


#: The one write a link's coverage row gets. Its identity is the run, the scope, the pair and the snapshot, so a second
#: verdict for the same pair lands on the row the first one wrote and carries the later reason; the plain insert the
#: check loop runs would raise on the unique key instead, which is the wrong answer for a re-verification inside one run
#: (ADR-057, H-2).
_LINK_ROW = text(
    "INSERT INTO coverage_records(project_id,run_id,scope_id,check_id,target,state,reason,eligible_count,"
    "reviewed_count,config_path) VALUES (:p,:r,:s,:k,:t,:st,:re,:e,:rv,:cp) "
    "ON CONFLICT (run_id,scope_id,check_id,target) DO UPDATE SET state=EXCLUDED.state, reason=EXCLUDED.reason, "
    "eligible_count=EXCLUDED.eligible_count, reviewed_count=EXCLUDED.reviewed_count, "
    "config_path=EXCLUDED.config_path")


def _write_link_rows(c: Connection, project_id: Any, run_id: Any, scope_id: Any,
                     rows: list[dict[str, Any]]) -> None:
    """Write the links' coverage rows: one statement per row, each one replacing the row it names."""
    for row in rows:
        c.execute(_LINK_ROW, {"p": project_id, "r": run_id, "s": scope_id, "k": row["check_id"],
                              "t": row["target"], "st": row["state"], "re": row["reason"],
                              "e": row["eligible_count"], "rv": row["reviewed_count"], "cp": row["config_path"]})


def _unnamed_coverage(coverage_records: list[dict[str, Any]], limitations: list[str]) -> list[str]:
    """Lines for every coverage record this run wrote that is not `executed` and that no limitation names yet.

    `not_applicable` is left out: it is its own list in the report, with its own reason, and repeating it in the
    limitations would say the same thing twice. Everything else that did not execute is something the reader was not
    told about, so it gets a line here even if a later state is added without one.
    """
    # A substring is not a name: "CAP-WK-001" inside "CAP-WK-0010" is another check, and matching it would leave a
    # check with no line because a different one happened to share its prefix. The renderer answers this same question
    # for the limitations section, so both ask it the same way (IMP-47).
    named = {rec["check_id"] for rec in coverage_records
             if any(names_a_run_check(line, (rec["check_id"],)) for line in limitations)}
    return [f"check {rec['check_id']} was not reviewed: {rec['reason'] or rec['state']}"
            for rec in sorted(coverage_records, key=lambda x: x["check_id"])
            # A link's row is not a check, so it is not a check that was not reviewed: its reason belongs to the link
            # the report already names, and a line here would call a link a check (ADR-057, H-2).
            if not is_link_row(rec["check_id"])
            and rec["state"] not in ("executed", "not_applicable") and rec["check_id"] not in named]


def _declared_inputs(c: Connection, project_id: Any, asset_id: Any, scope_id: Any,
                     source_artifact_version_id: Any) -> tuple[list[projection.DeclaredItem], Any]:
    """What the owner declared for this scope, and when the source version it was compared with was created.

    Two reads and no decision: the contracts and policies attached to the scope, and the imported observations recorded
    for the asset. Both are written now - the contract, policy and link routes attach the declared items, and the
    observation import records the observations - so the two sections are empty only when nothing has been declared for
    the scope, which is a different statement from a report that predates the sections. The source version's creation
    time is what ``stale`` is measured against.
    """
    items: list[projection.DeclaredItem] = []
    for row in c.execute(text(
        "SELECT a.kind, coalesce(a.label, a.kind) AS label, av.id AS av_id, av.digest, av.created_at, "
        "av.object_key, av.object_version, av.size_bytes "
        "FROM scope_artifacts sa "
        "JOIN artifact_versions av ON av.id = sa.artifact_version_id "
        "JOIN artifacts a ON a.id = av.artifact_id "
        "WHERE sa.scope_id = :s AND a.kind IN ('openapi', 'policy') ORDER BY a.kind, label"
    ), {"s": scope_id}):
        items.append(projection.declared_from_artifact(row))
    for row in c.execute(text(
        "SELECT id, source, captured_at, environment, content_digest FROM imported_observations "
        "WHERE project_id = :p AND asset_id = :a ORDER BY captured_at DESC, id"
    ), {"p": project_id, "a": asset_id}):
        items.append(projection.declared_from_observation(row))
    created = c.execute(text("SELECT created_at FROM artifact_versions WHERE id = :v"),
                        {"v": source_artifact_version_id}).scalar_one_or_none()
    return items, created


def _declared_bytes(store: ObjectStore, items: list[projection.DeclaredItem]) -> list[projection.DeclaredItem]:
    """Read every declared policy's bytes back from the store and check them against the digest its version recorded.

    A policy is a file the owner stored, and until now the report showed only what its row said about it: a label, a
    digest, a date. This reads the bytes themselves through the store's verifying read, so a version whose object is
    gone, or whose bytes no longer hash to the recorded digest, is a fact this run found instead of one a later reader
    discovers. Nothing here decides what the report says: the outcome is on the item, and the projection turns each one
    into a fixed sentence.

    A mismatch is not an error and never fails the run. The item is reported as stale, with the sentence that says the
    stored bytes did not match, and the rest of the report is published: losing a whole review because one declared file
    was replaced under it would be the wrong trade, since the findings were observed in the code and do not depend on it.
    """
    checked: list[projection.DeclaredItem] = []
    for item in items:
        if item.kind != "policy" or item.object_key is None or item.object_version is None or item.digest is None:
            checked.append(item)
            continue
        try:
            store.get_verified(item.object_key, item.object_version, item.digest)
        except ObjectDigestMismatch:
            checked.append(replace(item, bytes_state=projection.DECLARED_BYTES_MISMATCH))
        except ObjectStoreError:
            # Not found, unreachable or refused: there are no bytes to check the digest against either way, and a store
            # that is briefly down must not cost the run the report it was publishing.
            checked.append(replace(item, bytes_state=projection.DECLARED_BYTES_UNREADABLE))
        else:
            checked.append(replace(item, bytes_state=projection.DECLARED_BYTES_VERIFIED))
    return checked


def _model_summary(c: Connection, project_id: Any, run_id: Any) -> dict[str, Any]:
    """What the model layer did on this run, from the run's own rows: no prompt, no key, no provider text.

    ``provider`` and ``connection_id`` are the connection the scan pinned (null for a deterministic-only run), the
    counters are the review's own budget row, and ``models`` is what the provider was actually asked for. A reader can
    therefore tell "no model was configured", "a model ran and spent this much", and "the model was unreachable" (the
    fallbacks list) apart without reading a log.
    """
    row = connection_selection.run_summary(c, project_id=project_id, run_id=run_id)
    models = c.execute(
        text("SELECT DISTINCT model FROM model_usage WHERE project_id=:p AND run_id=:r AND model IS NOT NULL "
             "ORDER BY model"), {"p": project_id, "r": run_id}).scalars().all()
    return {"connection_id": str(row.connection_id) if row.connection_id is not None else None,
            "provider": row.provider, "calls": int(row.calls or 0), "charged_tokens": int(row.charged_tokens or 0),
            "stopped": bool(row.stopped), "models": list(models)}


@dataclass(frozen=True)
class Publication:
    """Everything publication needs, as values, so the call is one argument instead of eighteen.

    Adopted at this seam first because it is the widest: publication needs the scope row, the snapshot, the index, the
    plan, the analysis, the coverage inputs and the tool notes. A positional list that long is a place where two
    values of the same shape can be swapped without anything noticing, and nothing but this call site builds one.
    """

    ctx: Any
    snap: Any
    reg: Registry
    now: datetime
    index: CodeIndex
    plan: ScanPlan
    analysis: Analysis
    #: Where a declared policy's bytes are read back from, to check them against the digest their version recorded.
    store: ObjectStore
    inventory_note: str | None
    scanned: set[str]
    model_enabled: bool
    tool_notes: list[str] | None
    tool_scanned: dict[str, list[str] | None] | None
    tool_failures: dict[str, str] | None
    advisory_notes: list[str] | None
    tool_configs: dict[str, str] | None
    # Findings no registered capability owns, grouped by check id: check, severity, count, one example path. Recorded
    # and listed in coverage as unclaimed, counted in the run summary, and never a reason to call a run partial.
    unclaimed: list[dict[str, Any]] | None = None
    # Registered checks a non-exhaustive tool gave no verdict for: coverage omits them, and the notes below say so.
    unreported: list[str] | None = None
    # Registered checks an exhaustive-reporting tool failed to mention: coverage records them as skipped.
    penalised: list[str] | None = None
    #: One note per tool that left a check unknown, rendered into the limitations.
    incomplete_reporting: list[IncompleteReporting] | None = None


def fallback_limitations(fallbacks: list[dict[str, Any]]) -> list[str]:
    """One limitation per unit whose model was unreachable, in unit order.

    A report that carries a static answer has to say so where a reader of the document will meet it. The `fallbacks`
    field is what the screens read, and the PDF has no fields: its limitations are the only line of sight. The unit and
    the public reason code are the whole of it - the message and anything a provider said stay out, so a limitation can
    never carry a provider error string, and two runs of the same outage read the same way.

    The unit is followed by a space rather than a colon: the renderer decides which limitations are this run's own by
    matching a whole check id, and its token boundary excludes a colon, so ``agent:AGT-001: ...`` would match nothing and
    the line would be filed as a standing limitation - the place the renderer keeps for sentences identical on every
    report. A missing field is skipped rather than raised: this runs inside the publication transaction, and a report is
    not worth losing to a malformed entry.
    """
    lines: list[str] = []
    for entry in sorted(fallbacks, key=lambda item: str(item.get("unit", ""))):
        unit = str(entry.get("unit", "")).strip()
        if unit == "":
            continue
        reason = str(entry.get("reason", "unavailable"))
        lines.append(f"{unit} model judgment unavailable ({reason}); a static fallback was used and the deterministic "
                     "results stand for this unit")
    return lines


def publish(engine: Engine, job: leases.ClaimedJob, pub: Publication, *, move_stage: StageMove,
            set_run: RunState) -> str:
    """Write the run's findings, coverage and report in one transaction, then end the run and its job."""
    tool_notes = pub.tool_notes or []
    ctx, snap, reg, now, index = pub.ctx, pub.snap, pub.reg, pub.now, pub.index
    plan, analysis = pub.plan, pub.analysis
    inventory_note, scanned = pub.inventory_note, pub.scanned
    model_enabled = pub.model_enabled
    tool_scanned, tool_failures = pub.tool_scanned, pub.tool_failures
    advisory_notes, tool_configs = pub.advisory_notes, pub.tool_configs
    unclaimed = pub.unclaimed or []
    unreported = set(pub.unreported or [])
    p, r, scope = job.project_id, job.run_id, ctx.scope_id
    with engine.begin() as c:
        # Publication is the one transaction that runs long by design: one statement per finding. Its bound is wider
        # than the connection default for that reason, and transaction-local, so nothing else inherits it (ADR-035).
        widen_statement_timeout(c, PUBLISH_STATEMENT_TIMEOUT_MS)
        leases.require_current(c, job)
        runs.require_not_cancelled(c, r)  # last check before publication
        snapshot_id = inventory.record_snapshot(
            c, project_id=p, artifact_version_id=ctx.av_id, normalized_digest=snap.normalized_digest,
            exclusions=plan.exclusions + list(snap.exclusions))
        persist_files(c, p, snapshot_id, index)
        runs.attach_snapshot(c, p, r, scope, snapshot_id)
        files = {f.path: f for f in snap.files}
        # Clusters and decisions come from the analysis stage (D5), computed over the committed static-analysis
        # rows plus any agent candidates; tool observations were committed with their unit (D6) and are never
        # re-inserted here, so a resumed run publishes exactly what a fresh run would.
        occurrences: list[dict[str, Any]] = []
        rejected_claims = 0
        regressed = 0
        # The asset declaration the risk policy reads (ADR-036). It is read once, in this transaction, so every finding of
        # the run is assessed against the same declaration, and it is written onto each assessment beside the result.
        declared = assets.declaration(c, project_id=p, asset_id=ctx.asset_id)
        exposure = declared.exposure if declared is not None else "unknown"
        criticality = declared.criticality if declared is not None else "unknown"
        # The names the paper shows are recorded here, at scan time, and never read back from these tables: a project
        # renamed next month must not change what last month's report says it was.
        asset_name = declared.identifier if declared is not None else None
        project_name = projects.name_of(c, project_id=p)
        history, previous_run = lifecycle.load_history(c, p, ctx.asset_id, r)
        # One finding row per fingerprint, as the unique key says. A rejected model-only claim is not a finding (L1), so
        # it gets no finding row either.
        wanted: dict[str, str] = {}
        for cluster in analysis.clusters:
            claim_only = all(o.get("kind") == "agent_candidate" for o in cluster.observations)
            if not (claim_only and analysis.decisions[cluster.fingerprint].state == "rejected"):
                wanted.setdefault(cluster.fingerprint, cluster.weakness_id)
        finding_ids = service.upsert_findings(c, p, wanted)
        for cluster in analysis.clusters:
            decision = analysis.decisions[cluster.fingerprint]
            first_decision = analysis.first_decisions[cluster.fingerprint]
            is_agent = all(o.get("kind") == "agent_candidate" for o in cluster.observations)
            wk = cluster.weakness_id
            ev_ids: list[Any] = []
            ev_entries: list[dict[str, Any]] = []
            for obs in cluster.observations:
                loc = obs["locator"]
                agent_obs = obs.get("kind") == "agent_candidate"
                if agent_obs:  # agent observations are new: they exist only from this stage onward
                    obs_id = c.execute(
                        text("INSERT INTO observations(project_id,run_id,scope_id,tool_run_id,kind,rule_id,locator,normalized_payload) "
                             "VALUES (:p,:r,:s,NULL,'agent_candidate',:rule,CAST(:loc AS jsonb),CAST(:pl AS jsonb)) RETURNING id"),
                        {"p": p, "r": r, "s": scope, "rule": obs["rule_id"], "loc": json.dumps(loc),
                         "pl": json.dumps({"weakness_id": wk, **obs.get("payload", {})})}).scalar_one()
                    tool_run_id = None
                else:  # tool observations are already committed with the static-analysis unit (D6)
                    obs_id = obs["observation_id"]
                    tool_run_id = obs["tool_run"]
                ev_row = service.add_evidence(
                    c, project_id=p, run_id=r, scope_id=scope, artifact_version_id=ctx.av_id, locator=loc,
                    content_digest=files[loc["path"]].digest,
                    source_kind="agent_observation" if agent_obs else "tool_observation",
                    provenance={"tool_run_id": None if agent_obs else str(tool_run_id), "observation_id": str(obs_id),
                                "rule_id": obs["rule_id"]})
                service.link_evidence(c, project_id=p, run_id=r, observation_id=obs_id, evidence_id=ev_row)
                ev_ids.append(ev_row)
                ev_entries.append({"id": str(ev_row), "locator": loc, "content_digest": files[loc["path"]].digest,
                                   "source_kind": "agent_observation" if agent_obs else "tool_observation"})
            status = decision.state  # the validation policy decides (ADR-031); non-supported capability stays needs_review
            service.record_candidate(
                c, project_id=p, run_id=r, scope_id=scope, weakness_id=wk, evidence_ids=ev_ids, status=status,
                candidate_rationale=(
                    ("agent proposal: " + "; ".join(sorted({o["payload"]["claim"] for o in cluster.observations}))[:600]) if is_agent
                    else "rules " + ", ".join(sorted({o["rule_id"] for o in cluster.observations
                                                      if o.get("kind") != "agent_candidate"})) + " matched"),
                decision_rationale=decision.rationale, policy_version=decision.policy_version,
                origin="agent" if is_agent else "rule", method=decision.method,
                decisions=[first_decision] if first_decision is decision else [first_decision, decision])
            if is_agent and status == "rejected":
                # L1: a rejected model-only claim is not a finding. The candidate row, its evidence and both decisions
                # stay as the record of what was proposed and why it was rejected; no finding, occurrence, risk
                # assessment or report entry hands a reader a claim that is already rejected.
                rejected_claims += 1
                continue
            fp = cluster.fingerprint
            stored_finding = service.record_occurrence(c, project_id=p, run_id=r, scope_id=scope, weakness_id=wk,
                                                       fingerprint=fp, validation_state=status, evidence_ids=ev_ids,
                                                       finding_id=finding_ids[fp])
            fid, occ, stored = stored_finding.finding_id, stored_finding.occurrence_id, stored_finding.evidence_count
            # A finding the owner marked fixed that this run observed again is recorded as regressed, in the run's own
            # row, so the report says it came back instead of the state quietly changing under the owner.
            if dispositions.record_regression(c, p, fid, now):
                regressed += 1
            aliases = sorted({a for o in cluster.observations for a in o.get("payload", {}).get("aliases", [])}
                             | {o["locator"].get("advisory_id", "") for o in cluster.observations})
            risk = assess(reg.weaknesses.get(wk), status, stored, risk_signals.lookup(aliases),
                          risk_overrides.current(c, p, fid), exposure=exposure, criticality=criticality)
            service.record_risk_assessment(c, project_id=p, occurrence_id=occ, policy_version=POLICY_VERSION_RISK,
                                           severity=risk.severity, confidence=risk.confidence, priority=risk.priority,
                                           rationale=risk.rationale, exposure=exposure, criticality=criticality)
            first = cluster.observations[0]["locator"]
            loc0 = ({"path": cluster.path, "start_line": cluster.start_line, "end_line": cluster.end_line}
                    if "start_line" in first else dict(first))  # dependency findings have no line, only a package version
            occurrences.append({"finding_id": str(fid), "fingerprint": fp, "weakness_id": wk,
                                "weakness_name": (reg.weaknesses.get(wk) or {}).get("name"), "validation_state": status,
                                "locator": loc0, "evidence_digest": files[cluster.path].digest,
                                "merged_observations": len(cluster.observations), "severity": risk.severity,
                                "confidence": risk.confidence, "priority": risk.priority,
                                "exposure": exposure, "asset_criticality": criticality,
                                "occurrence_id": str(occ), "needs_review": status == "needs_review",
                                "origin": "agent" if is_agent else "rule", "agent_notes": analysis.notes.get(cluster.fingerprint, []),
                                "validation": {"evidence_level": decision.level, "method": decision.method,
                                               "policy_version": decision.policy_version, "predicates": decision.predicate_json(),
                                               "contradictions": list(decision.contradictions)},
                                "lifecycle": lifecycle.state_of(history, fp),
                                "evidence": sorted(ev_entries, key=lambda e: (json.dumps(e["locator"], sort_keys=True), e["id"])),
                                "suggested_resolution": (reg.weaknesses.get(wk) or {}).get("remediation")})
        coverage_states: list[tuple[str, str | None]] = []
        # The stored links this run's scope holds and could not confirm, read once, here, before the coverage records
        # are computed: the read is the run's snapshot of what the owner declared, so the rows this transaction writes
        # and the report body it stores are one answer (ADR-057, H-2).
        unverified_links = _unverified_links(c, p, scope)
        records = compute_coverage(reg.capabilities, snap.files, scanned, plan,
                                   {str(m["specifier"]) for m in index.external_modules},
                                   tool_scanned=tool_scanned, tool_failures=tool_failures,
                                   tool_configs=tool_configs, unverified_links=unverified_links)
        # A check the tool never mentioned is one it gave no verdict for. That is not evidence it ran and not
        # evidence it did not, so it is omitted below rather than recorded either way (ERR-14).
        records = mark_unreported(records, unreported, reg.capabilities)
        records = penalise_unreported(records, set(pub.penalised or ()), reg.capabilities)
        coverage_records: list[dict[str, Any]] = [
            {"check_id": rec.check_id, "state": rec.state, "reason": rec.reason,
             "eligible_count": rec.eligible, "reviewed_count": rec.reviewed,
             "config_path": rec.config_path} for rec in records]
        for rec in records:
            # not_applicable and declared skips (no lockfile) carry their reason but do not make a run partial; a
            # check whose eligible files were not read does, and so does a framework that is not supported (ADR-017),
            # so the report says what was not looked at
            coverage_states.append((rec.check_id, rec.reason if rec.state in ("failed", "skipped", "unsupported")
                                    and not rec.declared else None))
        # One row per check per target, in the record's own six-state vocabulary: the target is what the check was
        # pointed at, so a lockfile reader that read two of three lockfiles writes three rows and says which
        # (detection catalogue, step 0.3). The report itself reads the records above, one per check. A link's row comes
        # out of the same list and is written by the statement below instead: it is not a check, and its identity is
        # what makes a second verdict replace the first rather than collide with it.
        coverage_row_list = coverage_rows(reg.capabilities, snap.files, records, tool_scanned, reg.tools)
        for row in check_rows(coverage_row_list):
            c.execute(
                text("INSERT INTO coverage_records(project_id,run_id,scope_id,check_id,target,state,reason,"
                     "eligible_count,reviewed_count,config_path) VALUES (:p,:r,:s,:k,:t,:st,:re,:e,:rv,:cp)"),
                {"p": p, "r": r, "s": scope, "k": row["check_id"], "t": row["target"], "st": row["state"],
                 "re": row["reason"], "e": row["eligible_count"], "rv": row["reviewed_count"],
                 "cp": row["config_path"]})
        # The report merges the capability records with the agents' own so its coverage says exactly what
        # ran, model work included.
        # A finding no capability owns is not a gap in our coverage: there is no capability to be eligible, so it cannot
        # be executed or skipped. It is listed as seen-unclaimed, one row per check id with its severity, its count and
        # one example path, so the matrix says the tool saw it and the report does not print it. Step 1.6 works the list.
        for row in unclaimed:
            check_row = {"check_id": f"unclaimed:{row['tool_id']}:{row['check']}", "state": "unclaimed",
                         # a row that knows why it was refused says so in its own words; the unclaimed rows say the
                         # one thing that is true of them, which is that no registered capability owns the check
                         "reason": row.get("reason") or (
                             f"{row['count']} finding(s), severity {row['severity']}, "
                             f"example {row['example_path']}: no registered capability owns this check, "
                             f"so it is recorded and not reviewed"),
                         "eligible_count": 0, "reviewed_count": 0}
            coverage_records.append(check_row)
            c.execute(
                text("INSERT INTO coverage_records(project_id,run_id,scope_id,check_id,target,state,reason,"
                     "eligible_count,reviewed_count) VALUES (:p,:r,:s,:k,'.',:st,:re,:e,:rv)"),
                {"p": p, "r": r, "s": scope, "k": check_row["check_id"], "st": "unclaimed",
                 "re": check_row["reason"], "e": 0, "rv": 0})
        for ag in analysis.agents:  # (D5) specialists and the reviewer appear in coverage like any check (TRX-05)
            rec_ag: dict[str, Any] = {"check_id": f"agent:{ag.agent_id}", "state": ag.coverage,
                                      "reason": ag.coverage_reason if ag.coverage_reason is not None else ag.reason,
                                      "eligible_count": ag.eligible, "reviewed_count": ag.reviewed}
            coverage_records.append(rec_ag)
            c.execute(
                text("INSERT INTO coverage_records(project_id,run_id,scope_id,check_id,state,reason,eligible_count,reviewed_count) "
                     "VALUES (:p,:r,:s,:k,:st,:re,:e,:rv)"),
                {"p": p, "r": r, "s": scope, "k": rec_ag["check_id"], "st": rec_ag["state"], "re": rec_ag["reason"],
                 "e": rec_ag["eligible_count"], "rv": rec_ag["reviewed_count"]})
        # The links' rows, in their own statement: re-verification inside the same run replaces the verdict the earlier
        # read wrote, while a check keeps the plain insert above, which raises when one run records the same check
        # twice. The two are separate statements rather than one statement with a condition on the check id, so what a
        # row is decides how it is written and neither writer can reach the other's rows.
        _write_link_rows(c, p, r, scope, link_rows(coverage_row_list))
        executed_weaknesses = {reg.capabilities[rec.check_id]["weakness_id"] for rec in records
                               if rec.state == "executed" and rec.check_id in reg.capabilities}
        missing = lifecycle.record_missing(c, p, r, scope, history, {o["fingerprint"] for o in occurrences}, scanned,
                                           executed_weaknesses)
        by_state: dict[str, int] = {"new": 0, "persisting": 0, "reopened": 0}
        for o_ in occurrences:
            by_state[o_["lifecycle"]] += 1
        comparison = {"previous_run_id": str(previous_run) if previous_run else None, **by_state,
                      "not_observed": missing["not_observed"], "not_comparable": missing["not_comparable"]}
        # A run is partial when a registered check did not actually run - deterministic or model. The report
        # says so instead of claiming a complete review, and the limitations are derived from the coverage
        # records of this run.
        skipped = [(cid, why) for cid, why in coverage_states if why is not None]
        partial = bool(skipped) or analysis.partial or bool(tool_notes)
        # A gap is a count, and a count needs a read set, so the decision belongs to coverage.py beside the records it
        # reads: a tool that does not report which files it read leaves ``reviewed`` at zero without saying it read
        # nothing, and the difference would be an inference from silence (ERR-01, ERR-14).
        coverage_gaps = measured_gaps(records, reg.capabilities, tool_scanned)
        partial = partial or bool(coverage_gaps)
        base = [] if model_enabled else ["no model analysis: deterministic rules only"]
        limitations = base + [
            "risk is a rule-based policy: severity comes from the reviewed weakness record, plus KEV and EPSS signals from a "
            "pinned snapshot for dependency advisories, exposure escalation from the asset's declared exposure and business "
            "criticality, and an owner override when one is set; no CVSS vector is produced, and exposure is a declaration "
            "the owner makes because nothing in a repository proves internet reachability",
            "exploit signals: CISA KEV (CC0 1.0) and FIRST EPSS (published free of charge, attribution requested; "
            "no formal licence text exists as of 2026-12-02) from pinned snapshots"] + list(analysis.limitations)
        if regressed:
            limitations.append(f"{regressed} finding(s) the owner had marked fixed were observed again and are recorded "
                               "as regressed")
        if rejected_claims:
            limitations.append(f"{rejected_claims} model-only claim(s) were rejected by validation and are not published as findings; "
                               "they remain in the validation record")
        if unclaimed:
            findings_total = sum(row["count"] for row in unclaimed)
            by_severity: dict[str, int] = {}
            for row in unclaimed:
                by_severity[row["severity"]] = by_severity.get(row["severity"], 0) + row["count"]
            split = ", ".join(f"{n} {sev}" for sev, n in sorted(by_severity.items()))
            limitations.append(
                f"{findings_total} finding(s) across {len(unclaimed)} check id(s) fall outside the registered "
                f"capabilities ({split}); they are recorded as unclaimed in coverage, are not reviewed, and are "
                f"not counted as a gap in this review")
        limitations += [note.limitation() for note in (pub.incomplete_reporting or [])]
        limitations += list(tool_notes)
        limitations += [f"check {cid} did not run: {why}" for cid, why in skipped]
        limitations += [f"check {rec.check_id} read {rec.reviewed} of {rec.eligible} eligible files" for rec in coverage_gaps]
        if inventory_note:
            limitations.append(inventory_note)
        limitations += list(advisory_notes or [])
        limitations += [f"check {rec.check_id} skipped: {rec.reason}" for rec in records if rec.declared]
        # The static answers that stood in for model judgment (D4's fallback, surfaced at review level): marked
        # degraded, with the fixed safe message and the model accounting of the failed request. The field is what the
        # screens read; the limitation below is what a reader of the stored report or the PDF is told, because a document
        # has no fields. Both are built here, before the unnamed-coverage backstop, so that backstop sees these lines and
        # does not add its own sentence about the same unit.
        fallbacks = [{"unit": f"agent:{a.agent_id}", "reason": a.fallback.reason, "message": a.fallback.message,
                      "degraded": True, "model_calls": a.fallback.model_calls,
                      "charged_tokens": a.fallback.charged_tokens}
                     for a in analysis.agents if a.fallback is not None]
        limitations += fallback_limitations(fallbacks)
        # Z2, Ibrahim's decision of 5 December 2026: the report always states what was not reviewed and why. The lines
        # above are derived one source at a time, so a state nobody wrote a line for would be invisible to a reader.
        # This backstop is derived from the coverage records themselves and runs after them, so every record this run
        # wrote that is not `executed` is named in the report, and adding a new state cannot silently drop one.
        limitations += _unnamed_coverage(coverage_records, limitations)
        for f in index.files:
            if f.parse_state == "failed":
                limitations.append(f"code index: {f.path} could not be parsed ({f.reason})")
        unresolved = sum(1 for e in index.edges if e.state == "unresolved")
        if unresolved:
            limitations.append(f"code index: {unresolved} import, route or handler links could not be resolved inside the snapshot")
        counts = check_state_counts(coverage_records)
        scan_id = runs.scan_id(c, r)
        # nothing had anything to run on: every registered check was not applicable, or declared its own skip (no
        # lockfile). An `unsupported` framework record (ADR-017) is not a check that could have run, so it does not turn
        # an empty static-analysis stage into a completed one.
        # static_analysis and specialist_analysis were made terminal by their own stages, before this one began
        move_stage(c, job, stage_rows.VALIDATION, "completed", now, None)
        # An agent row still open now belongs to a dead generation; a published run shows none of them as running (H2).
        state.close_open_agents(c, p, r, state="failed", reason="internal_error", now=now)
        move_stage(c, job, stage_rows.REPORT, "completed", now, None)
        # Report v1 is the one stored source for everything the customer reads or exports. The export route returns
        # this body and never recomputes it from live tables. The named inapplicable checks are kept from report-0 next
        # to the coverage records: a consumer that only wants to know what was not checked should not have to filter them
        # out of the full coverage list, and the two views are derived from the same records so they cannot disagree.
        inapplicable = [{"check_id": rec["check_id"], "reason": rec["reason"]}
                        for rec in sorted(coverage_records, key=lambda x: x["check_id"])
                        if rec["state"] == "not_applicable"]
        # F0-8: the run manifest is the record of what this run was configured with - schema, classifier, versions,
        # budgets and the limits digest - and nothing read it back. The report carries it, so a reader can check a
        # finding against the versions and limits that produced it, and an export keeps it with the report it explains
        # instead of leaving the provenance in a table nobody queries.
        manifest_row = runs.manifest(c, project_id=p, run_id=r)
        manifest_ref = None if manifest_row is None else {
            "id": str(manifest_row["id"]), "schema_version": manifest_row["schema_version"],
            "classifier_version": manifest_row["classifier_version"], "versions": manifest_row["versions"],
            "budgets": manifest_row["budgets"], "config_digest": manifest_row["config_digest"]}
        # The code block under each finding is read here, once, and stored in the body: the report and its PDF stay a
        # pure function of the stored body. A block is kept only when the bytes hash to the digest the scan recorded
        # for that file, so an old scan shows the code it scanned; anything else is named in the limitations rather
        # than shown, because a block that cannot be proved would make the report lie.
        snippet_counts = attach_snippets(snap.root, occurrences)
        not_shown = {reason: count for reason, count in snippet_counts.items() if reason != "shown"}
        if not_shown:
            limitations.append(
                "code blocks: " + ", ".join(f"{count} finding(s) show no block ({reason})"
                                            for reason, count in sorted(not_shown.items()))
                + "; a block is shown only when the code still matches the digest recorded for that file at scan time")
        # The static answers that stood in for model judgment (D4's fallback, surfaced at review level): marked
        # degraded, with the fixed safe message and the model accounting of the failed request. The specialists and
        # the reviewer carry theirs here, and a reader of the report must be told that a model was unreachable and
        # that the deterministic findings are what stand.
        declared, source_created_at = _declared_inputs(c, p, ctx.asset_id, scope, ctx.av_id)
        declared = _declared_bytes(pub.store, declared)
        body = projection.build_body(projection.ReportInputs(
            run_id=str(r), scan_id=str(scan_id), project_id=str(p), project_name=project_name,
            asset_id=str(ctx.asset_id), asset_name=asset_name, artifact_version_id=str(ctx.av_id),
            scope_id=str(scope), partial=partial, generated_at=now, snapshot_digest=snap.normalized_digest,
            occurrences=occurrences, counts=counts, coverage_records=coverage_records,
            inapplicable=inapplicable, exclusions=plan.exclusions + list(snap.exclusions),
            comparison=comparison, limitations=limitations, code_index=index.summary(),
            manifest=manifest_ref, fallbacks=fallbacks, model=_model_summary(c, p, r),
            declared=declared, source_created_at=source_created_at,
        ))
        digest = projection.body_digest(body)
        # The name a downloaded report gets is fixed here, not at download time: the day the body says it was
        # generated, and its number among that project's reports for that day. The project row is locked first so two
        # publishes for one project serialise instead of reading the same highest number; the unique index on
        # (project_id, report_date, ordinal) is the backstop. A publish that fails rolls back, so it consumes no number.
        report.store(c, project_id=p, run_id=r, schema_version=projection.schema_number(), digest=digest, body=body,
                     report_date=now.date())
        # manifest_id is left as it is: it is the record of the pinned limits and versions this run used.
        set_run(c, job, "partial" if partial else "completed", now, terminal=True)
        leases.finish(c, job, "succeeded")
    return "partial" if partial else "completed"
