"""Stage ``static_analysis``: run the registered tools, or reload what a committed attempt already ran.

The unit is the whole stage: either every tool's result is committed with an immutable checkpoint in one transaction, or
a committed checkpoint is reloaded and verified against its digest and no tool runs again. The parallel fan-out and the
per-project result cache are here because they are how this stage does its work, not what the driver decides: the driver
hands in the parallelism it was given and whether the cache is on.

The notes this stage adds - an unmapped finding, an advisory snapshot version, what the dependency inventory read - are
collected here because they are the stage's own account of what it did, and the report's limitations quote them.
"""

from __future__ import annotations

import json
import logging
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Engine

from tracex.core.limits import Limits, repo_root
from tracex.core.snapshot import Snapshot
from tracex.deterministic.catalog import Registry
from tracex.deterministic.dispatch import cache as tool_cache_mod
from tracex.deterministic.dispatch.failure import ToolCancelled, ToolFailure
from tracex.deterministic.dispatch.run_all import run_tools
from tracex.deterministic.dispatch.runner import ToolResult, config_groups, merge_results, run_registered_tool
from tracex.deterministic.plan import ScanPlan, assemble_rule_dir, rule_checks, tools_to_run
from tracex.engine import checkpoints
from tracex.engine.recovery import RunCancelled
from tracex.engine.stages import failure_reason
from tracex.infrastructure.jobs import leases
from tracex.infrastructure.storage.objects import ObjectStore
from tracex.modules.code_intelligence.model import CodeIndex
from tracex.modules.dependencies.lockfiles import LockfileError, find_lockfiles, parse_lockfile
from tracex.modules.reviews import status as pub
from tracex.modules.reviews.coverage import IncompleteReporting, compute_coverage

log = logging.getLogger(__name__)

@dataclass(frozen=True)
class StaticStage:
    """What the static stage produced, as values: what the specialist stage and publication read from it."""

    scanned: set[str]
    tool_notes: list[str]
    #: What each tool reported reading. A ``None`` value is a tool that does not report a read set, which is not the
    #: same as a tool that read nothing (ERR-01).
    tool_scanned: dict[str, list[str] | None] | None
    tool_failures: dict[str, str] | None
    tool_configs: dict[str, str] | None
    advisory_notes: list[str]
    inventory_note: str | None
    no_files: bool
    # Findings no registered capability owns, grouped by check id: check, severity, count and one example path. They
    # are recorded, counted in the run summary and listed in the coverage matrix, and they never make a run partial.
    unclaimed: list[dict[str, Any]] = field(default_factory=list)
    # Registered rule ids a non-exhaustive tool gave no verdict for on this run. Coverage omits them from the
    # per-check result: unknown is neither executed nor skipped, and the note below is what a reader is told.
    unreported: list[str] = field(default_factory=list)
    # Registered rule ids an exhaustive-reporting tool failed to mention. Silence from that tool is evidence the check
    # did not run, so coverage records it as skipped with a reason, which is what makes such a run partial.
    penalised: list[str] = field(default_factory=list)
    #: One note per tool that left a check unknown, rendered into the report's limitations.
    incomplete_reporting: list[IncompleteReporting] = field(default_factory=list)


def run(engine: Engine, job: leases.ClaimedJob, store: ObjectStore, scope: Any, *, reg: Registry, limits: Limits,
        plan: ScanPlan, snap: Snapshot, index: CodeIndex, tool_root: Path, parallelism: int, tool_cache: bool,
        checkpoint: Any, cancelled: Callable[[], bool], now: datetime,
        clock: Callable[[], datetime]) -> StaticStage:
    """Run the static-analysis unit, or reload the one a committed attempt already ran.

    The unit is the whole stage: either every tool's result is committed with an immutable checkpoint in one fenced
    transaction, or a committed checkpoint is reloaded and verified against its digest and no tool runs again. A
    committed unit is never re-executed, so a resumed attempt analyses exactly what a fresh one would have.

    ``cancelled`` is the driver's stop check, asked while a tool runs so a cancel stops the analysis instead of waiting
    out its wall clock; ``clock`` is the same clock the review's wall clock is read against, used to stamp a cached
    result's age.
    """
    # A resumed unit may have recorded no per-tool mapping at all, and coverage answers that case differently from an
    # empty one: the absence is carried, not flattened.
    tool_scanned: dict[str, list[str] | None] | None
    if checkpoint is None:
        provenance: dict[str, str] = {}  # tool id -> "hit" or "miss", only when the cache is on

        def run_one(tool_id: str, stop: Callable[[], bool]) -> ToolResult:
            if stop():
                raise ToolCancelled()
            mode = reg.tools[tool_id].get("target_mode")
            targets = plan.targets if mode == "explicit_files" else None
            if mode == "lockfiles":
                targets = sorted({path for cap_id, check in plan.capabilities.items()
                                  if reg.capabilities[cap_id]["tool_id"] == tool_id for path in check.eligible})
            doc = (tool_cache_mod.inputs(reg, tool_id, project_id=job.project_id, artifact_digest=scope.digest,
                                         limits=limits, targets=targets,
                                         checks=rule_checks(reg, plan, tool_id))
                   if tool_cache else None)
            if doc is not None:
                hit = tool_cache_mod.lookup(engine, store, job.project_id, doc, clock())
                if hit is not None:
                    provenance[tool_id] = "hit"
                    return hit
            try:
                covered = rule_checks(reg, plan, tool_id)
                # One invocation carries one config file, and a check ships its own copy, so a tool that reads a config
                # is run once per distinct copy: each check runs under the file it shipped, and a check that tunes its
                # pack does not have to agree with the checks beside it.
                groups = config_groups(reg, reg.tools[tool_id], covered)
                with tempfile.TemporaryDirectory(prefix="tx-rules-") as rules:
                    per_config = [
                        run_registered_tool(
                            reg, tool_id, snap.root, tool_root, limits, targets=targets,
                            should_stop=stop, checks=group,
                            rules_dir=assemble_rule_dir(reg, group, Path(rules) / str(index)))
                        for index, group in enumerate(groups)]
                result = per_config[0] if len(per_config) == 1 else merge_results(per_config)
            except ToolFailure as exc:
                code = failure_reason(exc)
                message = pub.reason_message(code) if code != "internal_error" else pub.reason_message("tool_failed")
                if exc.facts.get("stderr_class") == 6:
                    message = "The analysis tool could not find a required file or executable."
                log.error("static tool incomplete: tool=%s code=%s facts=%s", tool_id, code, exc.facts)
                return ToolResult(tool_id, reg.tools[tool_id]["version"], "failed",
                                  exc.facts.get("elapsed_ms", 0), 0, 0,
                                  failure_reason=f"{tool_id}: {message}" +
                                  (f" (exit {exc.facts['exit_code']})" if "exit_code" in exc.facts else ""))
            if doc is not None:
                provenance[tool_id] = "miss"
                tool_cache_mod.store_result(engine, store, job.project_id, doc, result, clock())
            return result

        try:
            results = run_tools(tools_to_run(reg, snap.files), run_one, cancelled, parallelism)
        except ToolCancelled:
            raise RunCancelled() from None
        # The run's own read set: only the files a tool said it read. A tool that reports none contributes nothing here
        # rather than the whole tree it was handed (ERR-01).
        scanned = {pth for res in results for pth in (res.scanned_paths or [])}
        tool_scanned = {res.tool_id: res.scanned_paths for res in results}
        tool_failures = {res.tool_id: res.failure_reason for res in results if res.failure_reason is not None}
        # Which config file each check ran under, so the coverage record can say what shaped a verdict. The file is the
        # check's own copy, and a tool run once per distinct config names one per check.
        tool_configs = {check_id: path for res in results for check_id, path in res.config_paths.items()}
        tool_notes = sorted({n for res in results for n in res.notes})
        unclaimed = _unclaimed(results, reg)
        unreported, penalised, incomplete_reporting = _unreported(results, reg)
        advisory_notes = _advisory_snapshot_notes(plan, tool_scanned.get("osv-scanner") or [])
        inventory_note = _inventory_note(snap)  # measured once, and stored with the unit it describes
        checkpoints.commit(engine, job, reg, results, scanned, snap, plan, now, provenance, tool_notes,
                           advisory_notes, unclaimed, unreported, penalised,
                           [{"tool_id": n.tool_id, "checks": n.checks} for n in incomplete_reporting],
                           store=store, inventory_note=inventory_note)
    else:
        # A committed unit is never re-executed: reload what the committed attempt stored, verified
        # against the checkpoint's digest. The tools do not run again on this attempt.
        (scanned, tool_notes, tool_scanned, tool_failures, tool_configs,
         advisory_notes, unclaimed, unreported, penalised, stored_notes) = checkpoints.resume(engine, job, checkpoint)
        incomplete_reporting = [IncompleteReporting(str(n["tool_id"]), int(n["checks"])) for n in stored_notes]
        inventory_note = _note_for_resume(checkpoint, snap)
    no_files = _no_applicable_files(reg, snap, scanned, plan, index)
    return StaticStage(scanned, tool_notes, tool_scanned, tool_failures, tool_configs, advisory_notes, inventory_note,
                       no_files, unclaimed, unreported, penalised, incomplete_reporting)

def _note_for_resume(checkpoint: Any, snap: Any) -> str | None:
    """The inventory count a resumed attempt reports: the one its first attempt measured, when it recorded one.

    The tools do not run again on a resumed attempt, and neither does the count: it is the same tree and the same
    lockfiles, and re-reading every one of them to say the same sentence is work the committed unit already did
    (IMP-32). A unit committed before the note was carried has no key, and is measured here as it always was.
    """
    known, stored = checkpoints.stored_inventory_note(checkpoint)
    return stored if known else _inventory_note(snap)


def _inventory_note(snap) -> str | None:  # type: ignore[no-untyped-def]
    """What the dependency task read, from our own parser: a count, no package contents in the report."""
    paths = find_lockfiles([f.path for f in snap.files])
    if not paths:
        return None
    total, bad = 0, 0
    for path in paths:
        try:
            total += len(parse_lockfile(path, (snap.root / path).read_text(encoding="utf-8", errors="replace")).packages)
        except (LockfileError, RecursionError):
            bad += 1
    note = f"dependency inventory: {total} resolved packages from {len(paths) - bad} lockfile(s)"
    return note + (f"; {bad} lockfile(s) could not be parsed" if bad else "")

def _advisory_snapshot_notes(plan: ScanPlan, scanned_paths: list[str]) -> list[str]:
    """One line per ecosystem a scan actually matched against, naming the snapshot and its digest.

    The manifests are found by reading the snapshot directory rather than from a list here, and the ecosystems come
    from the scanner's own record, so an ecosystem added to either side is covered without editing this function.
    """
    root = repo_root() / "catalog" / "advisories" / "osv-snapshot"
    manifests: dict[str, dict[str, Any]] = {}
    for path in sorted(root.glob("SNAPSHOT*.json")):
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
            manifests[str(manifest["ecosystem"]).lower()] = manifest
        except (OSError, ValueError, KeyError, TypeError):
            continue
    scanned = set(scanned_paths)
    notes = []
    for check_id, check in sorted(plan.capabilities.items()):
        rule_id = getattr(check, "rule_id", "") or ""
        if not (rule_id.startswith("osv.") and rule_id.endswith(".advisory-match")):
            continue
        if not scanned.intersection(check.eligible):
            continue
        manifest = manifests.get(rule_id[len("osv."):-len(".advisory-match")])
        if manifest is None:
            notes.append(f"{check_id}: advisory snapshot metadata was unavailable.")
            continue
        notes.append(f"{manifest['ecosystem']} advisory snapshot: {manifest['version']} "
                     f"(OSV export last modified {manifest['export_last_modified']}; SHA-256 {manifest['zip_sha256']})")
    return notes

def _no_applicable_files(reg: Registry, snap: Any, scanned: set[str], plan: ScanPlan, index: CodeIndex) -> bool:
    """True when nothing had anything to run on: every registered check was not applicable or declared its own skip."""
    # The question here is applicability, not what each tool read: no per-tool read sets are supplied, so a check with
    # something to run on is neither not_applicable nor a declared skip, whatever its tool said about its reads.
    records = compute_coverage(reg.capabilities, snap.files, scanned, plan,
                               {str(m["specifier"]) for m in index.external_modules}, tool_scanned={})
    return all(rec.state == "not_applicable" or rec.declared for rec in records if not rec.check_id.startswith("framework:"))

def _unclaimed(results: list[Any], reg: Registry) -> list[dict[str, Any]]:
    """Findings no registered capability owns, grouped by check id: the check, its severity, how many, one example path.

    A tool with bundled checks finds things we have no capability for. Those observations are not published as findings,
    because an unregistered check has no reviewed weakness record, no severity policy and no remediation behind it. They
    are not dropped either: the run records them as unclaimed, so a reader can see that the tool saw something the report
    does not print, without a row per finding in the report. An unclaimed finding is not a gap in our coverage - the
    capability it would belong to does not exist - so it never makes a run partial. Step 1.6 works through the list.
    """
    groups: dict[tuple[str, str, str], dict[str, Any]] = {}
    for res in results:
        registered = {cap["rule_id"] for cap in reg.capabilities.values() if cap.get("tool_id") == res.tool_id}
        for obs in res.observations:
            if obs.get("rule_id") in registered:
                continue
            payload = obs.get("payload") or {}
            check = str(payload.get("check") or obs.get("rule_id") or "")
            severity = str(payload.get("severity") or "UNKNOWN").upper()
            path = str((obs.get("locator") or {}).get("path") or "")
            row = groups.setdefault((res.tool_id, check, severity),
                                    {"tool_id": res.tool_id, "check": check, "severity": severity, "count": 0,
                                     "example_path": path})
            row["count"] += 1
    return [groups[key] for key in sorted(groups)]


def _unreported(results: list[Any], reg: Registry
                ) -> tuple[list[str], list[str], list[IncompleteReporting]]:
    """The registered checks a tool gave no verdict for, split by what its output contract lets us conclude.

    A tool that declares exhaustive reporting names every check it evaluated, so a check it does not mention was not
    evaluated: those rule ids are penalised, and coverage records them as skipped. A tool that does not claim
    exhaustiveness - trivy is one - lists the checks its findings could have come from, so a check it does not mention
    is simply unknown: those rule ids are omitted from the per-check result and the run carries a note saying which
    tool left them unknown, which is not a reason to call the run partial. A tool that names no checks at all says
    nothing either way, and both lists stay empty for it.
    """
    unknown: set[str] = set()
    penalised: set[str] = set()
    notes: list[IncompleteReporting] = []
    for res in results:
        seen: frozenset[str] = res.checks_seen
        exhaustive = bool(getattr(res, "reports_checks", False))
        # The question is what the tool's output can answer, not how many checks one report happened to name. A tool
        # that reports findings only has no per-check verdict to be missing, whatever this run's output holds. A tool
        # that names verdicts and names none has given no verdict for every registered check it could have answered -
        # that is the empty report, and this branch used to read it as silence about the run (ERR-14).
        if not getattr(res, "names_verdicts", False):
            continue
        tool = reg.tools.get(res.tool_id) or {}
        missing = {str(rule_id) for check, rule_id in (tool.get("check_ids") or {}).items() if check not in seen}
        if not missing:
            continue
        if exhaustive:
            penalised |= missing
        else:
            unknown |= missing
            notes.append(IncompleteReporting(str(res.tool_id), len(missing)))
    return sorted(unknown), sorted(penalised), notes
