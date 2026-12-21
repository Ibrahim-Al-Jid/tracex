"""The static-analysis unit: what it commits, what a resumed attempt reloads, and how it proves it is the same unit.

A tool run's durable output is not one table. It is a ``tool_runs`` row, the observations that run produced, the
resource figures it cost, and one ``run_checkpoints`` row whose digest names the committed content. They are written in
one fenced transaction, so a crash either leaves the whole unit committed or leaves nothing: the next attempt resumes
from the checkpoint and never runs the tools twice.

This module holds that unit's own rules, out of the pipeline, because committing and resuming are the same decisions
read in two directions: what may be published, what the digest covers, and what a resumed attempt is allowed to
believe. The checkpoint row itself, its verification and its immutability belong to
:mod:`tracex.engine.recovery`.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, Engine, text

from tracex.core.snapshot import SnapshotFile
from tracex.deterministic.catalog import Registry, config_digest, rule_fingerprint
from tracex.deterministic.plan import ScanPlan
from tracex.engine import recovery
from tracex.infrastructure.jobs import leases
from tracex.infrastructure.storage.objects import ObjectStore
from tracex.modules.reviews import runs
from tracex.modules.reviews import stages as stage_rows

#: Why the publish filter refused a result for a check this catalogue ships, in the words the coverage row uses.
REFUSAL_WHY = {"path_outside_snapshot": "the path is not in the snapshot",
               "no_eligible_file": "no capability for that rule was planned to read that file"}


@dataclass(frozen=True)
class ObsRow:
    """One observation in the shape :func:`publishable_observations` filters, committed or fresh."""

    id: Any
    tool_run_id: Any
    rule_id: str
    locator: dict[str, Any]
    tool_id: str
    payload: dict[str, Any]
    identity: str | None = None
    #: What produced this observation. A dependency advisory is its own kind, and the advisory family's predicate reads
    #: it: persisting every observation as a rule match made that predicate impossible to pass.
    kind: str = "rule_match"


def result_rows(conn: Connection, job: leases.ClaimedJob) -> list[Any]:
    """Committed observations of the run, with the payload shape the publish filter expects."""
    rows = conn.execute(
        text("SELECT o.id, o.tool_run_id, o.rule_id, o.locator, o.normalized_payload, o.kind, t.tool_id "
             "FROM observations o JOIN tool_runs t ON t.project_id=o.project_id AND t.run_id=o.run_id "
             "AND t.id=o.tool_run_id WHERE o.project_id=:p AND o.run_id=:r ORDER BY o.created_at, o.id"),
        {"p": job.project_id, "r": job.run_id},
    ).all()
    return [ObsRow(r.id, r.tool_run_id, r.rule_id, r.locator, r.tool_id,
                   {k: v for k, v in dict(r.normalized_payload).items() if k not in ("weakness_id", "identity")},
                   dict(r.normalized_payload).get("identity"), r.kind or "rule_match") for r in rows]


def digest_rows(conn: Connection, job: leases.ClaimedJob) -> list[list[Any]]:
    """The canonical content of the committed static-analysis unit, for the checkpoint digest."""
    tool_rows = conn.execute(
        text("SELECT id, tool_id, tool_version, config_digest FROM tool_runs "
             "WHERE project_id=:p AND run_id=:r ORDER BY created_at, id"),
        {"p": job.project_id, "r": job.run_id},
    ).all()
    obs_rows = conn.execute(
        text("SELECT o.id, o.tool_run_id, o.rule_id, o.capability_id, o.rule_fingerprint, o.locator, "
             "o.normalized_payload, t.tool_id "
             "FROM observations o JOIN tool_runs t ON t.project_id=o.project_id AND t.run_id=o.run_id "
             "AND t.id=o.tool_run_id WHERE o.project_id=:p AND o.run_id=:r ORDER BY o.created_at, o.id"),
        {"p": job.project_id, "r": job.run_id},
    ).all()
    return (
        [[str(t.id), t.tool_id, t.tool_version, t.config_digest] for t in tool_rows]
        + [[str(o.id), str(o.tool_run_id), o.rule_id, o.capability_id, o.rule_fingerprint, dict(o.locator),
            dict(o.normalized_payload)] for o in obs_rows]
    )


def capability_for(reg: Registry, plan: ScanPlan, rule_id: str, tool_id: str, path: str) -> dict[str, Any] | None:
    """The capability a tool observation belongs to: the sibling whose plan carries this file.

    A rule id names a check the tool runs, not a capability: the advisory checks are one rule per ecosystem, and each
    lockfile that ecosystem writes is its own capability, so ``osv.pypi.advisory-match`` is both the requirements.txt
    capability and the poetry.lock one. Taking the first capability the registry lists therefore attributed a
    requirements.txt advisory to the poetry capability, whose plan has no eligible file on that tree, and the
    eligibility filter then dropped the observation: the tree reported the check executed and published nothing. The
    sibling whose plan names the path wins. A capability the plan does not carry at all still publishes, which is what
    a tool reporting on a file the planner never considered has always done.
    """
    candidates = [x for x in reg.capabilities.values() if x["rule_id"] == rule_id and x["tool_id"] == tool_id]
    for cap in candidates:
        planned = plan.capabilities.get(cap["id"])
        if planned is not None and path in planned.eligible:
            return cap
    return next((cap for cap in candidates if plan.capabilities.get(cap["id"]) is None), None)


def _refuse(refused: dict[str, dict[str, Any]] | None, tool_id: str, reason: str, path: str) -> None:
    """Count one result the filter refused, by tool and reason, keeping one example path for the report."""
    if refused is None:
        return
    by_reason = refused.setdefault(tool_id, {})
    row = by_reason.setdefault(reason, {"count": 0, "example_path": path})
    row["count"] += 1


def _observation_order(observation: dict[str, Any]) -> tuple[Any, ...]:
    """What an observation says, as a sort key: the only thing the published order may depend on.

    Two observations can share an identity - a secret's and a check's identity is the file it was found in (ERR-17) -
    and the cluster holding them takes its span, and so the report's snippet, from the first one it sees. The committed
    rows arrive ordered by ``created_at`` and then by the row id, and the id is a fresh UUID on every run, so rows
    written in one transaction tie and the tie is broken differently each time. This key is content only, with the row
    id last, so the same snapshot publishes the same order however the database returned the rows.
    """
    locator = observation.get("locator") or {}
    return (
        str(locator.get("path") or ""),
        _line(locator.get("start_line")),
        _line(locator.get("end_line")),
        str(observation.get("rule_id") or ""),
        str(observation.get("kind") or ""),
        str(observation.get("identity") or ""),
        str(observation.get("tool_id") or ""),
        json.dumps(observation.get("payload") or {}, sort_keys=True, default=str),
        str(observation.get("observation_id") or ""),
    )


def _line(value: Any) -> int:
    """A locator line as a number: a span the tool did not report sorts before every line it did."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def publishable_observations(reg: Registry, plan: ScanPlan, files: dict[str, SnapshotFile],
                             rows: list[Any], refused: dict[str, dict[str, Any]] | None = None
                             ) -> list[dict[str, Any]]:
    """The observations that may be published: known rule, path inside the snapshot, eligible.

    Each row needs ``rule_id``, ``tool_id``, ``locator``, ``payload`` and ``tool_run_id``; committed
    rows also carry ``id``. The filter runs at commit time and again at publish time (fresh and
    resumed rows take the same path), so a registry or plan that changed between attempts can only
    narrow, never widen, what a report claims.

    The result is ordered by the observations' own content, not by the order the rows arrived in: the caller builds
    findings from it, and a finding's span decides its snippet, so an order that varies between two runs of one
    snapshot would publish two different reports for the same code.
    """
    known: list[dict[str, Any]] = []
    for row in rows:
        locator = dict(row.locator)
        if locator["path"] not in files:
            _refuse(refused, row.tool_id, "path_outside_snapshot", locator["path"])
            continue  # path outside the snapshot: never publish
        cap = capability_for(reg, plan, row.rule_id, row.tool_id, locator["path"])
        if cap is None:
            # A rule no capability ships is not counted here: ``static._unclaimed`` records it per check id, with its
            # severity and its count, which is the better record. What is counted here is a rule we do ship, on a file
            # no capability for it was planned to read.
            if any(c["rule_id"] == row.rule_id and c["tool_id"] == row.tool_id for c in reg.capabilities.values()):
                _refuse(refused, row.tool_id, "no_eligible_file", locator["path"])
            continue
        known.append({"rule_id": row.rule_id, "locator": locator, "payload": dict(row.payload),
                      "weakness_id": cap["weakness_id"], "capability": cap, "tool_run": row.tool_run_id,
                      "tool_id": row.tool_id, "observation_id": getattr(row, "id", None),
                      "kind": row.kind or "rule_match",
                      **({"identity": row.identity} if row.identity else {})})
    known.sort(key=_observation_order)
    return known


#: The contract a committed static unit's payload is written under. A payload that does not carry it was written
#: before the unit recorded whether checks were omitted, and a resume cannot tell "nothing was omitted" from "this
#: payload cannot say" - so it fails closed instead of publishing coverage rows nobody can support (ERR-14).
OMISSION_DECISION = 1


class CheckpointPredatesOmissionDecision(Exception):
    """A committed static unit whose payload cannot say whether checks were omitted. The resume stops here."""


def store_raw_output(c: Connection, store: ObjectStore, *, project_id: Any, run_id: Any, tool_run_id: Any,
                     tool_id: str, raw_output: str) -> None:
    """Keep what one tool wrote, and point its row at it.

    The tool's own words are what a disputed finding is answered with, so they are kept beside the run that produced
    them. The key carries the content's digest, so the same output stored twice is one object and a changed output is a
    new one; the row keeps the key and version so a reader never has to guess which version it saw.
    """
    body = raw_output.encode("utf-8")
    key = f"projects/{project_id}/runs/{run_id}/tool-{tool_id}-{hashlib.sha256(body).hexdigest()[:12]}.txt"
    written = store.put(key, body)
    c.execute(text("UPDATE tool_runs SET raw_output_ref=:ref WHERE id=:id AND project_id=:p"),
              {"ref": f"{written.key}@{written.version}", "id": tool_run_id, "p": project_id})


def commit(engine: Engine, job: leases.ClaimedJob, reg: Registry, results: list[Any],
           scanned: set[str], snap: Any, plan: ScanPlan, now: datetime,
           provenance: dict[str, str] | None = None, tool_notes: list[str] | None = None,
           advisory_notes: list[str] | None = None, unclaimed: list[dict[str, Any]] | None = None,
           unreported: list[str] | None = None, penalised: list[str] | None = None,
           incomplete_reporting: list[dict[str, Any]] | None = None, store: ObjectStore | None = None,
           inventory_note: str | None = None) -> None:
    """Commit the static-analysis unit: tool runs, publishable observations and the unit's checkpoint.

    One fenced transaction, so a crash either leaves the whole unit committed (the next attempt resumes
    from it and the tools never run twice) or leaves nothing (the next attempt runs the tools again).
    The checkpoint payload carries the scanned-path set, the one product of the tool runs that has no
    table of its own and that coverage needs on resume.
    """
    files = {f.path: f for f in snap.files}
    with engine.begin() as c:
        leases.require_current(c, job)
        runs.require_not_cancelled(c, job.run_id)
        stage = stage_rows.stage_run_id(c, job.project_id, job.run_id, stage_rows.STATIC_ANALYSIS)
        scope = runs.scope_id(c, job.project_id, job.run_id)
        # What the publish filter refused, by tool and reason: carried to the checkpoint so the report can say it
        refused: dict[str, dict[str, Any]] = {}
        for res in results:
            # The config digest is the tool plus every check this run can report on, each by its own digest (C2): a
            # check owns its rules, so a run is identified by its checks rather than by the folder they used to share.
            # It is the tool run's own provenance. The run's manifest is a different row, recorded when the scan is
            # created and read back at publication: ``runs.manifest`` is called by the publish stage, and the report
            # body carries it so a reader can check a finding against the versions and limits that produced it
            # (blueprint 03, "immutable"; ERR-36). No endpoint reads this column, which is what it is: the digest of
            # the tool's configuration, kept with the run that used it.
            checks_here = [cid for cid, plan_entry in plan.capabilities.items()
                           if reg.capabilities.get(cid, {}).get("tool_id") == res.tool_id]
            # The digest of the tool's own output as it wrote it, taken before the record was scrubbed and cut
            # (IMP-21). Null where there is no single output to name: a tool invoked once per config has its
            # invocations merged, and a merged result carries no raw output and no digest of one. ``output_digest``,
            # the digest of the bytes that were stored (ERR-18), is a different value and is not written here.
            tool_run_id = c.execute(
                text("INSERT INTO tool_runs(project_id,run_id,stage_run_id,tool_id,tool_version,config_digest,state,"
                     "untruncated_output_digest) VALUES (:p,:r,:s,:t,:v,:cd,:state,:ud) RETURNING id"),
                {"p": job.project_id, "r": job.run_id, "s": stage, "t": res.tool_id, "v": res.tool_version,
                 "cd": config_digest(reg, res.tool_id, checks_here), "state": "failed" if res.failure_reason else "completed",
                 "ud": res.untruncated_output_digest}).scalar_one()
            if store is not None and res.raw_output:
                store_raw_output(c, store, project_id=job.project_id, run_id=job.run_id, tool_run_id=tool_run_id,
                                 tool_id=res.tool_id, raw_output=res.raw_output)
            # What the tool cost, for the operating stats (F2). Same transaction as the tool run, so a unit that is
            # committed has its figures and a unit that is not has none.
            # A cache hit did no analysis on this run, so it is counted as a hit and its stored figures are not
            # reported again as time spent; a miss is counted next to the figures of the run that did the work.
            served = (provenance or {}).get(res.tool_id)
            usage = [("cache_hit:" + res.tool_id, 0, 0, 0)] if served == "hit" else [
                (res.tool_id, res.cpu_ms, res.elapsed_ms, res.output_bytes)] + (
                [("cache_miss:" + res.tool_id, 0, 0, 0)] if served == "miss" else [])
            for task, cpu, ms, size in usage:
                c.execute(
                    text("INSERT INTO resource_usage(project_id,run_id,task_id,cpu_ms,elapsed_ms,bytes,tool_calls) "
                         "VALUES (:p,:r,:t,:cpu,:ms,:b,1)"),
                    {"p": job.project_id, "r": job.run_id, "t": task, "cpu": cpu, "ms": ms, "b": size})
            fresh = [ObsRow(None, tool_run_id, o["rule_id"], o["locator"], res.tool_id, dict(o.get("payload", {})),
                            o.get("identity"), o.get("kind") or "rule_match")
                     for o in res.observations]
            for obs in publishable_observations(reg, plan, files, fresh, refused):
                c.execute(
                    text("INSERT INTO observations(project_id,run_id,scope_id,tool_run_id,kind,rule_id,"
                         "capability_id,rule_fingerprint,locator,normalized_payload) "
                         "VALUES (:p,:r,:s,:t,:k,:rule,:cap,:fp,CAST(:loc AS jsonb),CAST(:pl AS jsonb))"),
                    {"p": job.project_id, "r": job.run_id, "s": scope, "t": tool_run_id, "k": obs["kind"],
                     "rule": obs["rule_id"], "cap": obs["capability"]["id"],
                     # the rule as it was when this row was made: an engine's rule edit is visible on the rows it made
                     "fp": rule_fingerprint(reg, obs["capability"]["id"], obs["rule_id"]),
                     "loc": json.dumps(obs["locator"]),
                     # a dependency advisory's identity is persisted so a resumed attempt clusters it the same way
                     "pl": json.dumps({"weakness_id": obs["weakness_id"], **obs["payload"],
                                       **({"identity": obs["identity"]} if obs.get("identity") else {})})})
        recovery.write(c, job, recovery.UNIT_STATIC_ANALYSIS,
                       recovery.digest_of(digest_rows(c, job)),
                       {"omission_decision": OMISSION_DECISION,
                        "scanned": sorted(scanned), "tool_notes": list(tool_notes or []),
                        # The dependency inventory the run measured, so a resumed attempt reports the count its first
                        # attempt took instead of reading and parsing every lockfile again (IMP-32).
                        "inventory_note": inventory_note,
                        "advisory_notes": list(advisory_notes or []),
                        # findings no registered capability owns: carried through a resume so a committed unit reports
                        # the same unclaimed list as the run that executed it
                        "unclaimed": list(unclaimed or []) + [
                            {"tool_id": tool_id, "check": f"refused:{reason}", "severity": "-",
                             "count": row["count"], "example_path": row["example_path"],
                             "reason": f"{row['count']} result(s) for checks this catalogue ships, example "
                                       f"{row['example_path']}: {REFUSAL_WHY[reason]}, so they are recorded and not "
                                       f"reviewed"}
                            for tool_id, by_reason in sorted(refused.items())
                            for reason, row in sorted(by_reason.items())],
                        # registered checks the tool never reported, so a resumed unit marks the same ones not observed
                        "unreported": list(unreported or []),
                        "penalised": list(penalised or []),
                        "incomplete_reporting": list(incomplete_reporting or []),
                        "tool_scanned": {res.tool_id: res.scanned_paths for res in results},
                        "tool_configs": {check_id: path for res in results for check_id, path in res.config_paths.items()},
                        "tool_failures": {res.tool_id: res.failure_reason for res in results if res.failure_reason}})


def stored_inventory_note(checkpoint: recovery.Checkpoint) -> tuple[bool, str | None]:
    """The inventory note a committed unit recorded, and whether it recorded one at all.

    A unit committed before the note was carried has no key, and that is not the same as a run with no lockfiles: the
    first means the count has to be measured again, the second means there was nothing to measure (IMP-32).
    """
    payload = checkpoint.payload or {}
    return ("inventory_note" in payload, payload.get("inventory_note"))


def resume(engine: Engine, job: leases.ClaimedJob, checkpoint: recovery.Checkpoint
           ) -> tuple[set[str], list[str], dict[str, list[str] | None] | None, dict[str, str],
                      dict[str, str], list[str], list[dict[str, Any]], list[str], list[str],
                      list[dict[str, Any]]]:
    """Reload a committed static-analysis unit instead of re-running it. The tools are not executed."""
    with engine.begin() as c:
        leases.require_current(c, job)
        recovery.verify(checkpoint, digest_rows(c, job))
    payload = checkpoint.payload or {}
    if payload.get("omission_decision") != OMISSION_DECISION:
        # Written before the unit recorded the omission decision, so the lists below are absent rather than empty and
        # a resume would publish executed rows with no verdict behind them. Failing here leaves the committed rows
        # untouched and the run failed, which the operator answers by starting the review again; replaying the unit
        # instead would add a second set of tool_runs and observations to the same run.
        raise CheckpointPredatesOmissionDecision(checkpoint.unit_id)
    return (set(payload.get("scanned", [])), list(payload.get("tool_notes", [])),
            payload.get("tool_scanned"), payload.get("tool_failures", {}), payload.get("tool_configs", {}),
            list(payload.get("advisory_notes", [])), list(payload.get("unclaimed", [])),
            list(payload.get("unreported", [])), list(payload.get("penalised", [])),
            list(payload.get("incomplete_reporting", [])))
