# REFERENCE SPIKE, not finished R1 work: deliberately minimal; R1 replaces or extends it. See docs/foundation/r1-boundary.md
"""Thin vertical spike: queued job -> isolated static analysis -> evidence -> findings -> published report.

Honest scope: one registered tool (Semgrep), one rule (WK-001), deterministic only, no model calls.
Every write that belongs to the job is fenced by ``leases.require_current`` and the run is re-checked
for cancellation before publication. Evidence stores locators and digests, never source snippets.
"""

from __future__ import annotations

import hashlib
import json
import logging
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, Engine, text

from tracex.core.limits import Limits
from tracex.infrastructure.jobs import leases
from tracex.infrastructure.storage.objects import ObjectStore
from tracex.intelligence.tools.applicability import ScanPlan, plan_scan
from tracex.intelligence.tools.dispatcher import ToolFailure, run_registered_tool
from tracex.intelligence.tools.registry import Registry, pack_digest, require_valid
from tracex.modules.code_intelligence.indexer import index_snapshot
from tracex.modules.code_intelligence.model import CodeIndex
from tracex.modules.code_intelligence.persist import persist_index
from tracex.modules.dependencies.lockfiles import LockfileError, find_lockfiles, parse_lockfile
from tracex.modules.findings import lifecycle
from tracex.modules.findings.identity import FP_VERSION, cluster_observations
from tracex.modules.ingestion.snapshot import SnapshotFile, extract_zip
from tracex.modules.ingestion.validators.archive import ArchiveRejected
from tracex.modules.reviews import status as pub
from tracex.modules.reviews.coverage import compute_coverage, eligible_files
from tracex.modules.risk import overrides as risk_overrides
from tracex.modules.risk import signals as risk_signals
from tracex.modules.risk.policy import POLICY_VERSION as POLICY_VERSION_RISK
from tracex.modules.risk.policy import assess

log = logging.getLogger(__name__)
POLICY_VERSION = "foundation-0"
REPORT_SCHEMA = "report-1"


class RunCancelled(Exception):
    pass


def _check_not_cancelled(conn: Connection, job: leases.ClaimedJob) -> None:
    state = conn.execute(text("SELECT state FROM review_runs WHERE id=:r FOR UPDATE"), {"r": job.run_id}).scalar_one()
    if state == "cancelled":
        raise RunCancelled()


def _set_run(conn: Connection, job: leases.ClaimedJob, state: str, now: datetime, terminal: bool = False) -> None:
    conn.execute(
        text("UPDATE review_runs SET state=:s, started_at=COALESCE(started_at,:n), "
             "ended_at=CASE WHEN :t THEN :n ELSE ended_at END, updated_at=:n WHERE id=:r"),
        {"s": state, "n": now, "t": terminal, "r": job.run_id},
    )


def _stage(conn: Connection, job: leases.ClaimedJob, stage_id: str, state: str, now: datetime,
           reason: str | None = None) -> None:
    """Move one stage row. Only a non-terminal stage moves, so a finished stage is never rewritten."""
    terminal = state in ("completed", "skipped", "failed", "cancelled")
    conn.execute(
        text("UPDATE stage_runs SET state=:s, reason=:re, started_at=CASE WHEN :s IN ('queued') THEN started_at "
             "ELSE COALESCE(started_at,:n) END, ended_at=CASE WHEN :t THEN :n ELSE ended_at END, updated_at=:n "
             "WHERE project_id=:p AND run_id=:r AND stage_id=:g AND state IN ('queued','running')"),
        {"s": state, "re": reason, "n": now, "t": terminal, "p": job.project_id, "r": job.run_id, "g": stage_id})


def _ensure_stages(conn: Connection, job: leases.ClaimedJob) -> None:
    """Scans created before stage rows existed (or by tests that insert runs directly) get their queued stages here."""
    for sid in pub.STAGE_IDS:
        conn.execute(
            text("INSERT INTO stage_runs(project_id,run_id,stage_id,state) VALUES (:p,:r,:g,'queued') "
                 "ON CONFLICT (project_id,run_id,stage_id,attempt) DO NOTHING"),
            {"p": job.project_id, "r": job.run_id, "g": sid})


def _close_open_stages(conn: Connection, job: leases.ClaimedJob, now: datetime, failed_stage: str | None,
                       reason: str | None) -> None:
    """On failure the current stage is failed and every later stage skipped; on cancel all open ones are cancelled."""
    if failed_stage is None:
        conn.execute(
            text("UPDATE stage_runs SET state='cancelled', ended_at=:n, updated_at=:n "
                 "WHERE project_id=:p AND run_id=:r AND state IN ('queued','running')"),
            {"n": now, "p": job.project_id, "r": job.run_id})
        return
    _stage(conn, job, failed_stage, "failed", now, reason)
    later = pub.STAGE_IDS[pub.STAGE_IDS.index(failed_stage) + 1:]
    for sid in later:
        _stage(conn, job, sid, "skipped", now, "upstream_failed")


def failure_reason(exc: BaseException) -> str:
    """Public reason code for an exception. Only allowlisted codes come out; exception text never does."""
    if isinstance(exc, ArchiveRejected):
        return "archive_rejected"
    return pub.reason_code(getattr(exc, "status", None) or getattr(exc, "code", None))


def process_job(
    engine: Engine, job: leases.ClaimedJob, store: ObjectStore, reg: Registry, limits: Limits, tool_root: Path,
    now: datetime,
) -> str:
    """Run the pipeline for a claimed job. Returns the final run state."""
    stage = "ingest"
    try:
        # Inside the try on purpose: a registry that fails validation is a fault of ours, and it has to end
        # the run as failed. Raised from outside, it escaped the worker's loop and the job came back for ever.
        require_valid(reg)
        with engine.begin() as c:
            leases.require_current(c, job)
            _check_not_cancelled(c, job)
            _set_run(c, job, "running", now)
            _ensure_stages(c, job)
            _stage(c, job, "ingest", "running", now)
            ctx = c.execute(
                text("SELECT s.id AS scope_id, s.asset_id, av.id AS av_id, av.object_key, av.object_version, av.digest "
                     "FROM run_scopes s JOIN artifacts a ON a.asset_id=s.asset_id AND a.project_id=s.project_id "
                     "JOIN artifact_versions av ON av.artifact_id=a.id AND av.project_id=a.project_id "
                     "WHERE s.run_id=:r ORDER BY av.created_at DESC LIMIT 1"),
                {"r": job.run_id},
            ).one()
        data = store.get(ctx.object_key, ctx.object_version)
        if hashlib.sha256(data).hexdigest() != ctx.digest:
            raise ToolFailure("artifact_digest_mismatch")
        with tempfile.TemporaryDirectory(prefix="tx-snap-") as td:
            snap = extract_zip(data, Path(td) / "src", limits)
            index = index_snapshot(snap, limits.code_index_max_file_bytes)  # reads text only, executes nothing
            plan = plan_scan(reg, snap.files, snap.root)  # what applies and what is left out, with reasons
            with engine.begin() as c:
                leases.require_current(c, job)
                _check_not_cancelled(c, job)
                _stage(c, job, "ingest", "completed", now)
                _stage(c, job, "static_analysis", "running", now)
            stage = "static_analysis"  # the stage a failure inside this block is recorded against
            results = [run_registered_tool(reg, tool_id, snap.root, "configuration", tool_root, limits,
                                           targets=plan.targets if tool_id == "semgrep" else None)
                       for tool_id in _tools_to_run(reg, snap.files)]
            inventory_note = _inventory_note(snap)
        return _publish(engine, job, ctx, snap, results, reg, now, index, plan, inventory_note)
    except RunCancelled:
        with engine.begin() as c:
            _close_open_stages(c, job, now, None, None)
            leases.finish(c, job, "cancelled")
        return "cancelled"
    except leases.StaleLease:
        raise
    except Exception as exc:  # noqa: BLE001 - recorded as failed run with a safe reason code
        log.error("run failed: %s detail=%s", type(exc).__name__, getattr(exc, "detail", ""), exc_info=True)
        reason = failure_reason(exc)
        with engine.begin() as c:
            leases.require_current(c, job)
            if c.execute(text("UPDATE review_runs SET state='failed', ended_at=:n, updated_at=:n "
                              "WHERE id=:r AND ended_at IS NULL"), {"n": now, "r": job.run_id}).rowcount:
                _close_open_stages(c, job, now, stage, reason)
            leases.finish(c, job, "failed")
        return f"failed:{reason}"


def _tools_to_run(reg: Registry, files: list[SnapshotFile]) -> list[str]:
    """A tool runs only when at least one of its capabilities has something to check; never run for nothing."""
    return sorted({c["tool_id"] for c in reg.capabilities.values() if eligible_files(c, files)})


def _inventory_note(snap) -> str | None:  # type: ignore[no-untyped-def]
    """What the dependency task read, from our own parser: a count, no package contents in the report."""
    npm = find_lockfiles([f.path for f in snap.files])
    if not npm:
        return None
    total, bad = 0, 0
    for path in npm:
        try:
            total += len(parse_lockfile(path, (snap.root / path).read_text(encoding="utf-8", errors="replace")).packages)
        except LockfileError:
            bad += 1
    note = f"dependency inventory: {total} resolved packages from {len(npm) - bad} lockfile(s)"
    return note + (f"; {bad} lockfile(s) could not be parsed" if bad else "")


# Two bind parameters per fingerprint, so a chunk stays far below the protocol's parameter limit while still being
# one round trip for a whole run's worth of findings.
FINDINGS_PER_STATEMENT = 500


def _finding_ids(c: Connection, project_id: Any, clusters: list[Any]) -> dict[str, Any]:
    """Resolve the finding row for every fingerprint of the run before the publish loop runs.

    Publishing used to upsert one finding per cluster inside the loop, so a run with a thousand findings made a
    thousand round trips for one question. The run's fingerprints are known before the loop, so they are upserted
    together: one statement per ``FINDINGS_PER_STATEMENT`` fingerprints, whatever the run holds.
    """
    wanted: dict[str, str] = {}
    for cluster in clusters:
        wanted.setdefault(cluster.fingerprint, cluster.weakness_id)  # one row per fingerprint, as the unique key says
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
        rows = c.execute(text(sql), params).all()
        ids.update({row.fingerprint: row.id for row in rows})
    return ids


def _publish(engine, job, ctx, snap, results, reg: Registry, now: datetime, index: CodeIndex,  # type: ignore[no-untyped-def]
             plan: ScanPlan, inventory_note: str | None = None) -> str:
    p, r, scope = job.project_id, job.run_id, ctx.scope_id
    with engine.begin() as c:
        leases.require_current(c, job)
        _check_not_cancelled(c, job)  # last check before publication
        snapshot_id = c.execute(
            text("INSERT INTO source_snapshots(project_id,artifact_version_id,normalized_digest) VALUES (:p,:a,:d) RETURNING id"),
            {"p": p, "a": ctx.av_id, "d": snap.normalized_digest}).scalar_one()
        persist_index(c, p, snapshot_id, index)
        stage = c.execute(text("SELECT id FROM stage_runs WHERE project_id=:p AND run_id=:r AND stage_id='static_analysis'"),
                          {"p": p, "r": r}).scalar_one()
        tool_runs: dict[str, Any] = {}
        for res in results:
            pack = reg.tools[res.tool_id].get("rule_pack", "configuration")
            # the config digest is the pack's own digest: rule files, rule ids and the pinned tool version (C2)
            tool_runs[res.tool_id] = c.execute(
                text("INSERT INTO tool_runs(project_id,run_id,stage_run_id,tool_id,tool_version,config_digest,state) "
                     "VALUES (:p,:r,:s,:t,:v,:cd,'completed') RETURNING id"),
                {"p": p, "r": r, "s": stage, "t": res.tool_id, "v": res.tool_version,
                 "cd": pack_digest(reg, pack)}).scalar_one()
        files = {f.path: f for f in snap.files}
        known_obs: list[dict[str, Any]] = []
        for res, obs in ((tr, o) for tr in results for o in tr.observations):
            cap = next((x for x in reg.capabilities.values() if x["rule_id"] == obs["rule_id"] and x["tool_id"] == res.tool_id), None)
            if cap is None or obs["locator"]["path"] not in files:
                continue  # unknown rule or path outside the snapshot: never publish
            planned = plan.capabilities.get(cap["id"])
            if planned is not None and obs["locator"]["path"] not in planned.eligible:
                continue  # the check was not applicable to this file (excluded or not eligible): never publish
            known_obs.append({**obs, "weakness_id": cap["weakness_id"], "capability": cap,
                              "tool_run": tool_runs[res.tool_id]})
        occurrences: list[dict[str, Any]] = []
        history, previous_run = lifecycle.load_history(c, p, ctx.asset_id, r)
        clusters = cluster_observations(known_obs, index)
        finding_ids = _finding_ids(c, p, clusters)
        for cluster in clusters:
            wk = cluster.weakness_id
            ev_ids: list[Any] = []
            ev_entries: list[dict[str, Any]] = []
            for obs in cluster.observations:
                loc = obs["locator"]
                obs_id = c.execute(
                    text("INSERT INTO observations(project_id,run_id,scope_id,tool_run_id,kind,rule_id,locator,normalized_payload) "
                         "VALUES (:p,:r,:s,:t,'rule_match',:rule,CAST(:loc AS jsonb),CAST(:pl AS jsonb)) RETURNING id"),
                    {"p": p, "r": r, "s": scope, "t": obs["tool_run"], "rule": obs["rule_id"], "loc": json.dumps(loc),
                     "pl": json.dumps({"weakness_id": wk, **obs.get("payload", {})})}).scalar_one()
                ev_row = c.execute(
                    text("INSERT INTO evidence(project_id,run_id,scope_id,artifact_version_id,locator,content_digest,"
                         "provenance,source_kind) VALUES (:p,:r,:s,:a,CAST(:loc AS jsonb),:d,CAST(:pv AS jsonb),"
                         "'tool_observation') RETURNING id"),
                    {"p": p, "r": r, "s": scope, "a": ctx.av_id, "loc": json.dumps(loc), "d": files[loc["path"]].digest,
                     "pv": json.dumps({"tool_run_id": str(obs["tool_run"]), "observation_id": str(obs_id),
                                      "rule_id": obs["rule_id"]})}
                ).scalar_one()
                ev_ids.append(ev_row)
                ev_entries.append({"id": str(ev_row), "locator": loc, "content_digest": files[loc["path"]].digest,
                                   "source_kind": "tool_observation"})
            caps = [o["capability"] for o in cluster.observations]
            # experimental capability => a person must still confirm: needs_review, never auto-validated
            supported = all(cap["support_state"] == "supported" for cap in caps)
            status = "validated" if supported else "needs_review"
            cand = c.execute(
                text("INSERT INTO candidates(project_id,run_id,scope_id,weakness_id,origin,rationale,disposition) "
                     "VALUES (:p,:r,:s,:w,'rule',:ra,:d) RETURNING id"),
                {"p": p, "r": r, "s": scope, "w": wk, "d": status,
                 "ra": "rules " + ", ".join(sorted({o["rule_id"] for o in cluster.observations})) + " matched"}).scalar_one()
            for n, ev_id in enumerate(ev_ids):
                c.execute(text("INSERT INTO candidate_evidence(project_id,run_id,candidate_id,evidence_id,role) "
                               "VALUES (:p,:r,:c,:e,:role)"),
                          {"p": p, "r": r, "c": cand, "e": ev_id, "role": "primary" if n == 0 else "supporting"})
            c.execute(
                text("INSERT INTO validation_decisions(project_id,run_id,candidate_id,method,policy_version,status,rationale) "
                     "VALUES (:p,:r,:c,'deterministic_rule',:v,:s,:ra)"),
                {"p": p, "r": r, "c": cand, "v": POLICY_VERSION, "s": status,
                 "ra": "capability " + ", ".join(sorted({cap["id"] for cap in caps}))
                       + (" is supported" if supported else " is not supported")})
            fp = cluster.fingerprint
            fid = finding_ids[fp]
            occ = c.execute(
                text("INSERT INTO finding_occurrences(project_id,finding_id,run_id,scope_id,validation_state,observation_state) "
                     "VALUES (:p,:f,:r,:s,:v,'observed') RETURNING id"),
                {"p": p, "f": fid, "r": r, "s": scope, "v": status}).scalar_one()
            for ev_id in ev_ids:
                c.execute(text("INSERT INTO finding_evidence(project_id,run_id,occurrence_id,evidence_id,relation) "
                               "VALUES (:p,:r,:o,:e,'supports')"), {"p": p, "r": r, "o": occ, "e": ev_id})
            stored = c.execute(text("SELECT count(*) FROM finding_evidence WHERE occurrence_id=:o"), {"o": occ}).scalar_one()
            aliases = sorted({a for o in cluster.observations for a in o.get("payload", {}).get("aliases", [])}
                             | {o["locator"].get("advisory_id", "") for o in cluster.observations})
            risk = assess(reg.weaknesses.get(wk), status, stored, risk_signals.lookup(aliases),
                          risk_overrides.current(c, p, fid))
            c.execute(
                text("INSERT INTO risk_assessments(project_id,occurrence_id,policy_version,severity,confidence,priority,rationale) "
                     "VALUES (:p,:o,:v,:s,:c,:pr,:ra)"),
                {"p": p, "o": occ, "v": POLICY_VERSION_RISK, "s": risk.severity, "c": risk.confidence, "pr": risk.priority,
                 "ra": risk.rationale})
            first = cluster.observations[0]["locator"]
            loc0 = ({"path": cluster.path, "start_line": cluster.start_line, "end_line": cluster.end_line}
                    if "start_line" in first else dict(first))  # dependency findings have no line, only a package version
            occurrences.append({"finding_id": str(fid), "fingerprint": fp, "weakness_id": wk, "validation_state": status,
                                "locator": loc0, "evidence_digest": files[cluster.path].digest,
                                "merged_observations": len(cluster.observations), "severity": risk.severity,
                                "confidence": risk.confidence, "priority": risk.priority,
                                "occurrence_id": str(occ), "needs_review": status == "needs_review",
                                "lifecycle": lifecycle.state_of(history, fp),
                                "evidence": sorted(ev_entries, key=lambda e: (json.dumps(e["locator"], sort_keys=True), e["id"])),
                                "suggested_resolution": (reg.weaknesses.get(wk) or {}).get("remediation")})
        scanned = {pth for res in results for pth in res.scanned_paths}
        coverage_states: list[tuple[str, str | None]] = []
        records = compute_coverage(reg.capabilities, snap.files, scanned, plan,
                                   {str(m["specifier"]) for m in index.external_modules})
        coverage_records: list[dict[str, Any]] = [
            {"check_id": rec.check_id, "state": rec.state, "reason": rec.reason,
             "eligible_count": rec.eligible, "reviewed_count": rec.reviewed} for rec in records]
        for rec in records:
            # not_applicable and declared skips (no lockfile) carry their reason but do not make a run partial; a
            # check whose eligible files were not read does, and so does a framework that is not supported (ADR-017),
            # so the report says what was not looked at
            coverage_states.append((rec.check_id, rec.reason if rec.state in ("skipped", "unsupported") and not rec.declared else None))
            c.execute(
                text("INSERT INTO coverage_records(project_id,run_id,scope_id,check_id,state,reason,eligible_count,reviewed_count) "
                     "VALUES (:p,:r,:s,:k,:st,:re,:e,:rv)"),
                {"p": p, "r": r, "s": scope, "k": rec.check_id, "st": rec.state, "re": rec.reason,
                 "e": rec.eligible, "rv": rec.reviewed})
        executed_weaknesses = {reg.capabilities[rec.check_id]["weakness_id"] for rec in records
                               if rec.state == "executed" and rec.check_id in reg.capabilities}
        missing = lifecycle.record_missing(c, p, r, scope, history, {o["fingerprint"] for o in occurrences}, scanned,
                                           executed_weaknesses)
        by_state: dict[str, int] = {"new": 0, "persisting": 0, "reopened": 0}
        for o_ in occurrences:
            by_state[o_["lifecycle"]] += 1
        comparison = {"previous_run_id": str(previous_run) if previous_run else None, **by_state,
                      "not_observed": missing["not_observed"], "not_comparable": missing["not_comparable"]}
        # A run is partial when a registered check did not actually run. The report says so instead of claiming a
        # complete review, and the limitations are derived from the coverage records of this run.
        skipped = [(cid, why) for cid, why in coverage_states if why is not None]
        partial = bool(skipped)
        limitations = ["no model analysis: deterministic rules only",
                       "risk is a rule-based policy: severity comes from the reviewed weakness record, plus KEV and EPSS signals from a "
                       "pinned snapshot for dependency advisories and an owner override when one is set; no CVSS vector or exposure data",
                       "exploit signals: CISA KEV (CC0 1.0) and FIRST EPSS (published free of charge, attribution requested; "
                       "no formal licence text exists as of 2026-12-02) from pinned snapshots"]
        limitations += [f"check {cid} did not run: {why}" for cid, why in skipped]
        if inventory_note:
            limitations.append(inventory_note)
        limitations += [f"check {rec.check_id} skipped: {rec.reason}" for rec in records if rec.declared]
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
        no_files = all(rec.state == "not_applicable" or rec.declared
                       for rec in records if not rec.check_id.startswith("framework:"))
        _stage(c, job, "static_analysis", "skipped" if no_files else "completed", now,
               "no_applicable_files" if no_files else None)
        _stage(c, job, "report", "completed", now)
        # Report v1 is the one stored source for everything the customer reads or exports. The export route returns
        # this body and never recomputes it from live tables. The named inapplicable checks are kept from report-0 next
        # to the coverage records: a consumer that only wants to know what was not checked should not have to filter them
        # out of the full coverage list, and the two views are derived from the same records so they cannot disagree.
        inapplicable = [{"check_id": rec["check_id"], "reason": rec["reason"]}
                        for rec in sorted(coverage_records, key=lambda x: x["check_id"])
                        if rec["state"] == "not_applicable"]
        payload = {"schema_version": REPORT_SCHEMA, "run_id": str(r), "scan_id": str(scan_id),
                   "status": "partial" if partial else "completed", "generated_at": now.isoformat(),
                   "snapshot_digest": snap.normalized_digest,
                   "scopes": [{"scope_id": str(scope), "asset_id": str(ctx.asset_id), "perspective": "source"}],
                   "findings": sorted(occurrences, key=lambda o: (o["weakness_id"], o["locator"]["path"],
                                                                  o["locator"].get("start_line", 0), o["fingerprint"])),
                   "coverage": {"counts": dict(sorted(counts.items())),
                                "records": sorted(coverage_records, key=lambda x: x["check_id"])},
                   "not_applicable": inapplicable,
                   "exclusions": plan.exclusions + list(snap.exclusions),
                   "comparison": comparison,
                   "limitations": limitations, "partial": partial, "code_index": index.summary()}
        body = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(body.encode()).hexdigest()
        c.execute(  # unique per run: a duplicate publication raises instead of replacing
            text("INSERT INTO reports(project_id,run_id,schema_version,projection_digest,payload_ref) VALUES (:p,:r,1,:d,:ref)"),
            {"p": p, "r": r, "d": digest, "ref": "inline:" + body})
        # manifest_id is left as it is: it is the record of the pinned limits and versions this run used.
        _set_run(c, job, "partial" if partial else "completed", now, terminal=True)
        leases.finish(c, job, "succeeded")
    return "partial" if partial else "completed"
