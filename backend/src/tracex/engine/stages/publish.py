"""Stage ``report``: write the run's rows and its report in one transaction, and end the run.

Publication is the one transaction that runs long by design - one statement per finding - and it is also the last place a
cancel or a lost claim is checked, so a run that ends here ends with a report or with nothing. Every number in the body
comes from rows this transaction just wrote: the coverage records, the risk assessments and the code blocks read from the
snapshot the scan ran on.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, Engine, text

from tracex.deterministic.adjudicate.risk import POLICY_VERSION as POLICY_VERSION_RISK
from tracex.deterministic.adjudicate.risk import assess
from tracex.deterministic.catalog import Registry
from tracex.deterministic.plan import ScanPlan
from tracex.engine import recovery
from tracex.engine import state as stage_state
from tracex.engine.stages.validation import Analysis
from tracex.infrastructure.database.session import PUBLISH_STATEMENT_TIMEOUT_MS, widen_statement_timeout
from tracex.infrastructure.jobs import leases
from tracex.intelligence.orchestration.units import UnitOutcome
from tracex.modules.code_intelligence.model import CodeIndex
from tracex.modules.code_intelligence.persist import persist_index
from tracex.modules.findings import lifecycle, service
from tracex.modules.reviews import projection
from tracex.modules.reviews.coverage import compute_coverage
from tracex.modules.reviews.snippets import attach_snippets
from tracex.modules.risk import overrides as risk_overrides
from tracex.modules.risk import signals as risk_signals

POLICY_VERSION = "foundation-0"
REPORT_SCHEMA = projection.REPORT_SCHEMA  # the body itself is built in projection.py; this names it here
#: The stored row's numeric form of REPORT_SCHEMA. It moves with the string: the reports table says 2 when the body says
#: report-2, so a reader can tell a body written before the names were recorded from one written after.
REPORT_SCHEMA_VERSION = 3

#: The two writes only the driver makes, handed in so this module needs no import of the driver it runs under: moving a
#: stage row, and ending the run's own row.
StageMove = Callable[[Connection, leases.ClaimedJob, str, str, datetime, str | None], None]
RunState = Callable[..., None]

def _unnamed_coverage(coverage_records: list[dict[str, Any]], limitations: list[str]) -> list[str]:
    """Lines for every coverage record this run wrote that is not `executed` and that no limitation names yet.

    `not_applicable` is left out: it is its own list in the report, with its own reason, and repeating it in the
    limitations would say the same thing twice. Everything else that did not execute is something the reader was not
    told about, so it gets a line here even if a later state is added without one.
    """
    named = {rec["check_id"] for rec in coverage_records
             if any(rec["check_id"] in line for line in limitations)}
    return [f"check {rec['check_id']} was not reviewed: {rec['reason'] or rec['state']}"
            for rec in sorted(coverage_records, key=lambda x: x["check_id"])
            if rec["state"] not in ("executed", "not_applicable") and rec["check_id"] not in named]


def _model_summary(c: Connection, project_id: Any, run_id: Any) -> dict[str, Any]:
    """What the model layer did on this run, from the run's own rows: no prompt, no key, no provider text.

    ``provider`` and ``connection_id`` are the connection the scan pinned (null for a deterministic-only run), the
    counters are the review's own budget row, and ``models`` is what the provider was actually asked for. A reader can
    therefore tell "no model was configured", "a model ran and spent this much", and "the model was unreachable" (the
    fallbacks list) apart without reading a log.
    """
    row = c.execute(
        text("SELECT mc.id AS connection_id, mc.provider, rb.calls, rb.charged_tokens, rb.stopped "
             "FROM review_runs r LEFT JOIN model_connections mc ON mc.id=r.model_connection_id "
             "LEFT JOIN review_budgets rb ON rb.project_id=r.project_id AND rb.run_id=r.id "
             "WHERE r.project_id=:p AND r.id=:r"), {"p": project_id, "r": run_id}).one()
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
    inventory_note: str | None
    scanned: set[str]
    outcomes: list[UnitOutcome]
    model_enabled: bool
    tool_notes: list[str] | None
    tool_scanned: dict[str, list[str]] | None
    tool_failures: dict[str, str] | None
    advisory_notes: list[str] | None
    tool_configs: dict[str, str] | None


def publish(engine: Engine, job: leases.ClaimedJob, pub: Publication, *, move_stage: StageMove,
            set_run: RunState) -> str:
    """Write the run's findings, coverage and report in one transaction, then end the run and its job."""
    tool_notes = pub.tool_notes or []
    ctx, snap, reg, now, index = pub.ctx, pub.snap, pub.reg, pub.now, pub.index
    plan, analysis = pub.plan, pub.analysis
    inventory_note, scanned, outcomes = pub.inventory_note, pub.scanned, pub.outcomes
    model_enabled = pub.model_enabled
    tool_scanned, tool_failures = pub.tool_scanned, pub.tool_failures
    advisory_notes, tool_configs = pub.advisory_notes, pub.tool_configs
    p, r, scope = job.project_id, job.run_id, ctx.scope_id
    with engine.begin() as c:
        # Publication is the one transaction that runs long by design: one statement per finding. Its bound is wider
        # than the connection default for that reason, and transaction-local, so nothing else inherits it (ADR-035).
        widen_statement_timeout(c, PUBLISH_STATEMENT_TIMEOUT_MS)
        leases.require_current(c, job)
        recovery.require_not_cancelled(c, job)  # last check before publication
        snapshot_id = c.execute(
            text("INSERT INTO source_snapshots(project_id,artifact_version_id,normalized_digest,exclusions) "
                 "VALUES (:p,:a,:d,CAST(:x AS jsonb)) RETURNING id"),
            {"p": p, "a": ctx.av_id, "d": snap.normalized_digest,
             "x": json.dumps(plan.exclusions + list(snap.exclusions))}).scalar_one()
        persist_index(c, p, snapshot_id, index)
        c.execute(text("UPDATE run_scopes SET snapshot_id=:snapshot WHERE project_id=:p AND run_id=:r AND id=:s"),
                  {"snapshot": snapshot_id, "p": p, "r": r, "s": scope})
        files = {f.path: f for f in snap.files}
        # Clusters and decisions come from the analysis stage (D5), computed over the committed static-analysis
        # rows plus any agent candidates; tool observations were committed with their unit (D6) and are never
        # re-inserted here, so a resumed run publishes exactly what a fresh run would.
        occurrences: list[dict[str, Any]] = []
        rejected_claims = 0
        # The asset declaration the risk policy reads (ADR-036). It is read once, in this transaction, so every finding of
        # the run is assessed against the same declaration, and it is written onto each assessment beside the result.
        declared = c.execute(text("SELECT exposure,criticality,identifier FROM assets WHERE id=:a AND project_id=:p"),
                             {"a": ctx.asset_id, "p": p}).first()
        exposure = declared.exposure if declared is not None else "unknown"
        criticality = declared.criticality if declared is not None else "unknown"
        # The names the paper shows are recorded here, at scan time, and never read back from these tables: a project
        # renamed next month must not change what last month's report says it was.
        asset_name = declared.identifier if declared is not None else None
        project_name = c.execute(text("SELECT name FROM projects WHERE id=:p"), {"p": p}).scalar_one_or_none()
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
                ev_row = c.execute(
                    text("INSERT INTO evidence(project_id,run_id,scope_id,artifact_version_id,locator,content_digest,"
                         "provenance,source_kind) VALUES (:p,:r,:s,:a,CAST(:loc AS jsonb),:d,CAST(:pv AS jsonb),"
                         ":sk) RETURNING id"),
                    {"p": p, "r": r, "s": scope, "a": ctx.av_id, "loc": json.dumps(loc), "d": files[loc["path"]].digest,
                     "sk": "agent_observation" if agent_obs else "tool_observation",
                     "pv": json.dumps({"tool_run_id": None if agent_obs else str(tool_run_id), "observation_id": str(obs_id),
                                       "rule_id": obs["rule_id"]})}
                ).scalar_one()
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
        records = compute_coverage(reg.capabilities, snap.files, scanned, plan,
                                   {str(m["specifier"]) for m in index.external_modules},
                                   tool_scanned=tool_scanned, tool_failures=tool_failures,
                                   tool_configs=tool_configs)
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
            c.execute(
                text("INSERT INTO coverage_records(project_id,run_id,scope_id,check_id,state,reason,"
                     "eligible_count,reviewed_count,config_path) VALUES (:p,:r,:s,:k,:st,:re,:e,:rv,:cp)"),
                {"p": p, "r": r, "s": scope, "k": rec.check_id, "st": rec.state, "re": rec.reason,
                 "e": rec.eligible, "rv": rec.reviewed, "cp": rec.config_path})
        # The model units' own coverage rows were committed with their activity (D6); the report merges
        # them with the capability records so its coverage says exactly what ran, model work included.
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
        unit_rows: Sequence[Any] = []
        if outcomes:
            unit_rows = c.execute(
                text("SELECT check_id, state, reason, eligible_count, reviewed_count FROM coverage_records "
                     "WHERE project_id=:p AND run_id=:r AND check_id LIKE 'specialist:%' ORDER BY check_id"),
                {"p": p, "r": r}).all()
            coverage_records += [{"check_id": u.check_id, "state": u.state, "reason": u.reason,
                                  "eligible_count": u.eligible_count, "reviewed_count": u.reviewed_count}
                                 for u in unit_rows]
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
        units_not_run = [(u.check_id, u.reason) for u in unit_rows if u.state in ("failed", "budget_limited")]
        partial = bool(skipped) or analysis.partial or bool(units_not_run) or bool(tool_notes)
        coverage_gaps = [rec for rec in records if rec.state == "executed" and rec.reviewed < rec.eligible]
        partial = partial or bool(coverage_gaps)
        if outcomes:
            # D6's unit activity never changes findings on its own; the analysis stage's validation policy does (D5)
            base = ["specialist unit activity is recorded per unit (D6); findings change only through the analysis "
                    "stage's validation policy"]
        else:
            base = [] if model_enabled else ["no model analysis: deterministic rules only"]
        limitations = base + [
            "risk is a rule-based policy: severity comes from the reviewed weakness record, plus KEV and EPSS signals from a "
            "pinned snapshot for dependency advisories, exposure escalation from the asset's declared exposure and business "
            "criticality, and an owner override when one is set; no CVSS vector is produced, and exposure is a declaration "
            "the owner makes because nothing in a repository proves internet reachability",
            "exploit signals: CISA KEV (CC0 1.0) and FIRST EPSS (published free of charge, attribution requested; "
            "no formal licence text exists as of 2026-12-02) from pinned snapshots"] + list(analysis.limitations)
        if rejected_claims:
            limitations.append(f"{rejected_claims} model-only claim(s) were rejected by validation and are not published as findings; "
                               "they remain in the validation record")
        limitations += list(tool_notes)
        limitations += [f"check {cid} did not run: {why}" for cid, why in skipped]
        limitations += [f"check {cid} did not run: {why}" for cid, why in units_not_run]
        limitations += [f"check {rec.check_id} read {rec.reviewed} of {rec.eligible} eligible files" for rec in coverage_gaps]
        if inventory_note:
            limitations.append(inventory_note)
        limitations += list(advisory_notes or [])
        limitations += [f"check {rec.check_id} skipped: {rec.reason}" for rec in records if rec.declared]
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
        counts: dict[str, int] = {}
        for rec_ in coverage_records:
            counts[rec_["state"]] = counts.get(rec_["state"], 0) + 1
        scan_id = c.execute(text("SELECT review_id FROM review_runs WHERE id=:r"), {"r": r}).scalar_one()
        # nothing had anything to run on: every registered check was not applicable, or declared its own skip (no
        # lockfile). An `unsupported` framework record (ADR-017) is not a check that could have run, so it does not turn
        # an empty static-analysis stage into a completed one.
        # static_analysis and specialist_analysis were made terminal by their own stages, before this one began
        move_stage(c, job, stage_state.VALIDATION, "completed", now)
        # An agent row still open now belongs to a dead generation; a published run shows none of them as running (H2).
        c.execute(text("UPDATE agent_runs SET state='failed', reason='internal_error', ended_at=:n, updated_at=:n "
                       "WHERE project_id=:p AND run_id=:r AND state IN ('queued','running')"), {"n": now, "p": p, "r": r})
        move_stage(c, job, stage_state.REPORT, "completed", now)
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
        manifest_row = c.execute(
            text("SELECT id, schema_version, classifier_version, versions, budgets, config_digest "
                 "FROM run_manifests WHERE project_id=:p AND run_id=:r"), {"p": p, "r": r}).mappings().first()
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
        # degraded, with the fixed safe message and the model accounting of the failed request. Model units carry
        # theirs (D6); the specialists and the reviewer carry theirs here, because a run that dispatched them through
        # the worker's seam never produces a model unit at all, and a reader of the report must still be told that a
        # model was unreachable and that the deterministic findings are what stand.
        fallbacks = [{"unit": o.key, "reason": o.fallback.reason, "message": o.fallback.message, "degraded": True,
                      "model_calls": o.fallback.model_calls, "charged_tokens": o.fallback.charged_tokens}
                     for o in outcomes if o.fallback is not None]
        fallbacks += [{"unit": f"agent:{a.agent_id}", "reason": a.fallback.reason, "message": a.fallback.message,
                       "degraded": True, "model_calls": a.fallback.model_calls,
                       "charged_tokens": a.fallback.charged_tokens}
                      for a in analysis.agents if a.fallback is not None]
        body = projection.build_body(projection.ReportInputs(
            run_id=str(r), scan_id=str(scan_id), project_id=str(p), project_name=project_name,
            asset_id=str(ctx.asset_id), asset_name=asset_name, artifact_version_id=str(ctx.av_id),
            scope_id=str(scope), partial=partial, generated_at=now, snapshot_digest=snap.normalized_digest,
            occurrences=occurrences, counts=counts, coverage_records=coverage_records,
            inapplicable=inapplicable, exclusions=plan.exclusions + list(snap.exclusions),
            comparison=comparison, limitations=limitations, code_index=index.summary(),
            manifest=manifest_ref, fallbacks=fallbacks, model=_model_summary(c, p, r),
        ))
        digest = projection.body_digest(body)
        # The name a downloaded report gets is fixed here, not at download time: the day the body says it was
        # generated, and its number among that project's reports for that day. The project row is locked first so two
        # publishes for one project serialise instead of reading the same highest number; the unique index on
        # (project_id, report_date, ordinal) is the backstop. A publish that fails rolls back, so it consumes no number.
        report_date = now.date()
        c.execute(text("SELECT id FROM projects WHERE id=:p FOR UPDATE"), {"p": p})
        ordinal = c.execute(
            text("SELECT coalesce(max(ordinal), 0) + 1 FROM reports WHERE project_id=:p AND report_date=:d"),
            {"p": p, "d": report_date}).scalar_one()
        c.execute(  # unique per run: a duplicate publication raises instead of replacing
            text("INSERT INTO reports(project_id,run_id,schema_version,projection_digest,payload_ref,report_date,ordinal) "
                 "VALUES (:p,:r,:v,:d,:ref,:rd,:o)"),
            {"p": p, "r": r, "v": REPORT_SCHEMA_VERSION, "d": digest, "ref": "inline:" + body,
             "rd": report_date, "o": ordinal})
        # manifest_id is left as it is: it is the record of the pinned limits and versions this run used.
        set_run(c, job, "partial" if partial else "completed", now, terminal=True)
        leases.finish(c, job, "succeeded")
    return "partial" if partial else "completed"
