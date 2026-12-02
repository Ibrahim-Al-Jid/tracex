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
from tracex.modules.ingestion.snapshot import extract_zip

log = logging.getLogger(__name__)
POLICY_VERSION = "foundation-0"
FP_VERSION = 1


class RunCancelled(Exception):
    pass


def _fingerprint(weakness_id: str, path: str, rule_id: str) -> str:
    return hashlib.sha256(f"fp{FP_VERSION}|{weakness_id}|{rule_id}|{path}".encode()).hexdigest()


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


def process_job(
    engine: Engine, job: leases.ClaimedJob, store: ObjectStore, reg: Registry, limits: Limits, tool_root: Path,
    now: datetime,
) -> str:
    """Run the pipeline for a claimed job. Returns the final run state."""
    require_valid(reg)
    try:
        with engine.begin() as c:
            leases.require_current(c, job)
            _check_not_cancelled(c, job)
            _set_run(c, job, "running", now)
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
            tool_id = "semgrep"
            plan = plan_scan(reg, snap.files, snap.root)  # what applies and what is left out, with reasons
            result = run_registered_tool(reg, tool_id, snap.root, "configuration", tool_root, limits, targets=plan.targets)
        return _publish(engine, job, ctx, snap, result, reg, now, index, plan)
    except RunCancelled:
        with engine.begin() as c:
            leases.finish(c, job, "cancelled")
        return "cancelled"
    except leases.StaleLease:
        raise
    except Exception as exc:  # noqa: BLE001 - recorded as failed run with a safe reason code
        log.error("run failed: %s detail=%s", type(exc).__name__, getattr(exc, "detail", ""), exc_info=True)
        reason = getattr(exc, "status", None) or getattr(exc, "code", None) or type(exc).__name__
        with engine.begin() as c:
            leases.require_current(c, job)
            c.execute(text("UPDATE review_runs SET state='failed', ended_at=:n, updated_at=:n WHERE id=:r AND ended_at IS NULL"),
                      {"n": now, "r": job.run_id})
            leases.finish(c, job, "failed")
        return f"failed:{reason}"


def _publish(engine, job, ctx, snap, result, reg: Registry, now: datetime, index: CodeIndex, plan: ScanPlan) -> str:  # type: ignore[no-untyped-def]
    p, r, scope = job.project_id, job.run_id, ctx.scope_id
    with engine.begin() as c:
        leases.require_current(c, job)
        _check_not_cancelled(c, job)  # last check before publication
        snapshot_id = c.execute(
            text("INSERT INTO source_snapshots(project_id,artifact_version_id,normalized_digest) VALUES (:p,:a,:d) RETURNING id"),
            {"p": p, "a": ctx.av_id, "d": snap.normalized_digest}).scalar_one()
        persist_index(c, p, snapshot_id, index)
        stage = c.execute(
            text("INSERT INTO stage_runs(project_id,run_id,stage_id,state,started_at,ended_at) "
                 "VALUES (:p,:r,'static_analysis','completed',:n,:n) RETURNING id"), {"p": p, "r": r, "n": now}).scalar_one()
        tool_run = c.execute(
            text("INSERT INTO tool_runs(project_id,run_id,stage_run_id,tool_id,tool_version,config_digest,state) "
                 "VALUES (:p,:r,:s,:t,:v,:cd,'completed') RETURNING id"),
            {"p": p, "r": r, "s": stage, "t": result.tool_id, "v": result.tool_version,
             "cd": pack_digest(reg, "configuration")}).scalar_one()
        files = {f.path: f for f in snap.files}
        occurrences: list[dict[str, Any]] = []
        for obs in result.observations:
            cap = next((x for x in reg.capabilities.values() if x["rule_id"] == obs["rule_id"]), None)
            if cap is None or obs["locator"]["path"] not in files:
                continue  # unknown rule or path outside the snapshot: never publish
            if obs["locator"]["path"] not in plan.capabilities[cap["id"]].eligible:
                continue  # the check was not applicable to this file (excluded or not eligible): never publish
            wk = cap["weakness_id"]
            loc = obs["locator"]
            obs_id = c.execute(
                text("INSERT INTO observations(project_id,run_id,scope_id,tool_run_id,kind,rule_id,locator,normalized_payload) "
                     "VALUES (:p,:r,:s,:t,'rule_match',:rule,CAST(:loc AS jsonb),CAST(:pl AS jsonb)) RETURNING id"),
                {"p": p, "r": r, "s": scope, "t": tool_run, "rule": obs["rule_id"], "loc": json.dumps(loc),
                 "pl": json.dumps({"weakness_id": wk})}).scalar_one()
            ev_id = c.execute(
                text("INSERT INTO evidence(project_id,run_id,scope_id,artifact_version_id,locator,content_digest,provenance,source_kind) "
                     "VALUES (:p,:r,:s,:a,CAST(:loc AS jsonb),:d,CAST(:pv AS jsonb),'tool_observation') RETURNING id"),
                {"p": p, "r": r, "s": scope, "a": ctx.av_id, "loc": json.dumps(loc), "d": files[loc["path"]].digest,
                 "pv": json.dumps({"tool_run_id": str(tool_run), "observation_id": str(obs_id)})}).scalar_one()
            # experimental capability => a person must still confirm: needs_review, never auto-validated
            status = "validated" if cap["support_state"] == "supported" else "needs_review"
            cand = c.execute(
                text("INSERT INTO candidates(project_id,run_id,scope_id,weakness_id,origin,rationale,disposition) "
                     "VALUES (:p,:r,:s,:w,'rule',:ra,:d) RETURNING id"),
                {"p": p, "r": r, "s": scope, "w": wk, "ra": f"rule {obs['rule_id']} matched", "d": status}).scalar_one()
            c.execute(text("INSERT INTO candidate_evidence(project_id,run_id,candidate_id,evidence_id,role) "
                 "VALUES (:p,:r,:c,:e,'primary')"),
                      {"p": p, "r": r, "c": cand, "e": ev_id})
            c.execute(
                text("INSERT INTO validation_decisions(project_id,run_id,candidate_id,method,policy_version,status,rationale) "
                     "VALUES (:p,:r,:c,'deterministic_rule',:v,:s,:ra)"),
                {"p": p, "r": r, "c": cand, "v": POLICY_VERSION, "s": status, "ra": f"capability {cap['id']} is {cap['support_state']}"})
            fp = _fingerprint(wk, loc["path"], obs["rule_id"])
            fid = c.execute(
                text("INSERT INTO findings(project_id,fingerprint_version,fingerprint,weakness_id) VALUES (:p,:v,:f,:w) "
                     "ON CONFLICT (project_id,fingerprint_version,fingerprint) DO UPDATE SET updated_at=EXCLUDED.updated_at RETURNING id"),
                {"p": p, "v": FP_VERSION, "f": fp, "w": wk}).scalar_one()
            occ = c.execute(
                text("INSERT INTO finding_occurrences(project_id,finding_id,run_id,scope_id,validation_state,observation_state) "
                     "VALUES (:p,:f,:r,:s,:v,'observed') RETURNING id"),
                {"p": p, "f": fid, "r": r, "s": scope, "v": status}).scalar_one()
            c.execute(text("INSERT INTO finding_evidence(project_id,run_id,occurrence_id,evidence_id,relation) "
                 "VALUES (:p,:r,:o,:e,'supports')"),
                      {"p": p, "r": r, "o": occ, "e": ev_id})
            c.execute(
                text("INSERT INTO risk_assessments(project_id,occurrence_id,policy_version,severity,confidence,priority,rationale) "
                     "VALUES (:p,:o,:v,'unassessed','low','triage','Risk scoring is not part of the foundation spike')"),
                {"p": p, "o": occ, "v": POLICY_VERSION})
            occurrences.append({"finding_id": str(fid), "weakness_id": wk, "validation_state": status, "locator": loc,
                                "evidence_digest": files[loc["path"]].digest})
        scanned = set(result.scanned_paths)
        coverage_states: list[tuple[str, str | None]] = []
        for cap in reg.capabilities.values():
            cp = plan.capabilities[cap["id"]]
            eligible = list(cp.eligible)
            reviewed = [p_ for p_ in eligible if p_ in scanned]  # what the tool actually read, not an estimate
            if cp.state == "not_applicable":
                state, reason = "not_applicable", cp.reason
            elif not reviewed:
                state, reason = "failed", "the analyser read none of the eligible files"
            else:
                state, reason = "executed", None
            # not_applicable is a disposition, not a gap: it does not make the run partial
            coverage_states.append((cap["id"], reason if state == "failed" else None))
            c.execute(
                text("INSERT INTO coverage_records(project_id,run_id,scope_id,check_id,state,reason,eligible_count,reviewed_count) "
                     "VALUES (:p,:r,:s,:k,:st,:re,:e,:rv)"),
                {"p": p, "r": r, "s": scope, "k": cap["id"], "st": state, "re": reason,
                 "e": len(eligible), "rv": len(reviewed)})
        # A run is partial when a registered check did not actually run. The report says so instead of claiming a
        # complete review, and the limitations are derived from the coverage records of this run.
        skipped = [(cid, why) for cid, why in coverage_states if why is not None]
        partial = bool(skipped)
        limitations = [f"{len(reg.rules)} deterministic rules, no model analysis, risk unassessed"]
        limitations += [f"check {cid} did not run: {why}" for cid, why in skipped]
        for f in index.files:
            if f.parse_state == "failed":
                limitations.append(f"code index: {f.path} could not be parsed ({f.reason})")
        unresolved = sum(1 for e in index.edges if e.state == "unresolved")
        if unresolved:
            limitations.append(f"code index: {unresolved} import, route or handler links could not be resolved inside the snapshot")
        payload = {"schema_version": "report-0", "run_id": str(r), "snapshot_digest": snap.normalized_digest,
                   "findings": sorted(occurrences, key=lambda o: (o["weakness_id"], o["locator"]["path"], o["locator"]["start_line"])),
                   "limitations": limitations, "partial": partial, "code_index": index.summary(),
                   "exclusions": plan.exclusions + list(snap.exclusions),
                   "not_applicable": [{"check_id": k, "reason": v.reason}
                                      for k, v in sorted(plan.capabilities.items()) if v.state == "not_applicable"]}
        body = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(body.encode()).hexdigest()
        c.execute(  # unique per run: a duplicate publication raises instead of replacing
            text("INSERT INTO reports(project_id,run_id,schema_version,projection_digest,payload_ref) VALUES (:p,:r,0,:d,:ref)"),
            {"p": p, "r": r, "d": digest, "ref": "inline:" + body})
        # manifest_id is left as it is: it is the record of the pinned limits and versions this run used.
        _set_run(c, job, "partial" if partial else "completed", now, terminal=True)
        leases.finish(c, job, "succeeded")
    return "partial" if partial else "completed"
