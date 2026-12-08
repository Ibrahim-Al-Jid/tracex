# Foundation 0 reference slice extended in Phase 1. See docs/foundation/phase-boundary.md
"""Thin vertical spike: queued job -> isolated static analysis -> evidence -> findings -> published report.

Honest scope: one registered tool (Semgrep), one rule (WK-001), deterministic only, no model calls unless
the caller hands the run model units. Every write that belongs to the job is fenced by
``leases.require_current`` and the run is re-checked for cancellation before publication. Evidence stores
locators and digests, never source snippets.

D6 added persisted activity and partial recovery on top of the spike flow: the static-analysis unit
commits its tool runs and observations with an immutable checkpoint, a reclaimed job resumes from
committed checkpoints instead of re-running the tools, model units (Phase 1, handed in by the caller) run
through ``intelligence/orchestration/units.py`` with persisted activity and a static fallback, and the
published report's coverage says exactly what ran, including the units that did not.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import shutil
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import IntegrityError

from tracex.core.limits import Limits, repo_root
from tracex.infrastructure.database.session import PUBLISH_STATEMENT_TIMEOUT_MS, widen_statement_timeout
from tracex.infrastructure.jobs import leases
from tracex.infrastructure.storage.objects import ObjectStore
from tracex.intelligence.models.budget import ReviewBudget, SharedReviewBudget
from tracex.intelligence.orchestration import units as orchestration
from tracex.intelligence.orchestration.units import ModelUnit, UnitOutcome
from tracex.intelligence.tools.applicability import ScanPlan, plan_scan
from tracex.intelligence.tools.dispatcher import ToolCancelled, ToolFailure, ToolResult, run_registered_tool
from tracex.intelligence.tools.registry import Registry, config_digest, require_valid
from tracex.modules.code_intelligence.indexer import index_snapshot
from tracex.modules.code_intelligence.model import CodeIndex
from tracex.modules.code_intelligence.persist import persist_index
from tracex.modules.dependencies.lockfiles import LockfileError, find_lockfiles, parse_lockfile
from tracex.modules.findings import lifecycle, service
from tracex.modules.ingestion.snapshot import SnapshotFile, extract_zip
from tracex.modules.ingestion.validators.archive import ArchiveRejected
from tracex.modules.reviews import recovery, stages
from tracex.modules.reviews import status as pub
from tracex.modules.reviews import tool_cache as tool_cache_mod
from tracex.modules.reviews.analysis import Analysis, SpecialistSeam, run_specialists, validate
from tracex.modules.reviews.coverage import compute_coverage, eligible_files
from tracex.modules.reviews.recovery import Checkpoint, RunCancelled
from tracex.modules.reviews.snippets import attach_snippets
from tracex.modules.reviews.static_run import run_tools
from tracex.modules.risk import overrides as risk_overrides
from tracex.modules.risk import signals as risk_signals
from tracex.modules.risk.policy import POLICY_VERSION as POLICY_VERSION_RISK
from tracex.modules.risk.policy import assess

log = logging.getLogger(__name__)
POLICY_VERSION = "foundation-0"
REPORT_SCHEMA = "report-3"
#: The stored row's numeric form of REPORT_SCHEMA. It moves with the string: the reports table says 2 when the body says
#: report-2, so a reader can tell a body written before the names were recorded from one written after.
REPORT_SCHEMA_VERSION = 3


class WallClockExceeded(Exception):
    """The review used its whole wall clock (``review_wall_seconds``), so it stops before starting more work.

    A reason code of its own, so a run stopped this way reads as the bound it hit rather than as an internal fault.
    """

    code = "review_wall_seconds_exceeded"


def _require_within_wall_clock(deadline: datetime | None, clock: Callable[[], datetime]) -> None:
    """Stop before the next piece of work when the review's wall clock is spent.

    Checked between stages rather than inside a tool: the analyzer already has its own timeout, and this bound is the
    envelope around the whole review, including the stages that run no tool.
    """
    if deadline is not None and clock() > deadline:
        raise WallClockExceeded()


def _check_not_cancelled(conn: Connection, job: leases.ClaimedJob) -> None:
    state = conn.execute(text("SELECT state FROM review_runs WHERE id=:r FOR UPDATE"), {"r": job.run_id}).scalar_one()
    if state == "cancelled":
        raise RunCancelled()


def _finish_cancelled(conn: Connection, job: leases.ClaimedJob, now: datetime) -> None:
    """Make the run row terminal as cancelled, close its open stages and close the job.

    The run row is written here because a run can end cancelled without the owner's stop having written it: a tool that
    a failing sibling stopped raises ``ToolCancelled``, which reaches this handler while the run row still says
    running. It used to be closed through the job and the stages only, so the run stayed ``running`` with no report and
    nothing recorded why it stopped. A run that already ended is left as it is.
    """
    conn.execute(text("UPDATE review_runs SET state='cancelled', ended_at=:n, updated_at=:n "
                      "WHERE id=:r AND ended_at IS NULL"), {"n": now, "r": job.run_id})
    _close_open_stages(conn, job, now, None, None)
    leases.finish(conn, job, "cancelled")


def _set_run(conn: Connection, job: leases.ClaimedJob, state: str, now: datetime, terminal: bool = False) -> None:
    conn.execute(
        text("UPDATE review_runs SET state=:s, started_at=COALESCE(started_at,:n), "
             "ended_at=CASE WHEN :t THEN :n ELSE ended_at END, updated_at=:n WHERE id=:r"),
        {"s": state, "n": now, "t": terminal, "r": job.run_id},
    )


def _stage(conn: Connection, job: leases.ClaimedJob, stage_id: str, state: str, now: datetime,
           reason: str | None = None) -> None:
    """Move one stage row, through the module that owns every write to stage_runs."""
    stages.move(conn, job.project_id, job.run_id, stage_id, state, now, reason)


def _ensure_stages(conn: Connection, job: leases.ClaimedJob) -> None:
    """Scans created before stage rows existed (or by tests that insert runs directly) get their queued stages here."""
    stages.ensure(conn, job.project_id, job.run_id)


def _close_open_stages(conn: Connection, job: leases.ClaimedJob, now: datetime, failed_stage: str | None,
                       reason: str | None) -> None:
    """On failure the current stage is failed and every later stage skipped; on cancel all open ones are cancelled."""
    conn.execute(  # an agent still running when the run ends never stays "running": failed on failure, cancelled on cancel
        text("UPDATE agent_runs SET state=:s, reason=:re, ended_at=:n, updated_at=:n "
             "WHERE project_id=:p AND run_id=:r AND state IN ('queued','running')"),
        {"s": "cancelled" if failed_stage is None else "failed", "re": None if failed_stage is None else reason,
         "n": now, "p": job.project_id, "r": job.run_id})
    if failed_stage is None:
        stages.cancel_open(conn, job.project_id, job.run_id, now)
        return
    stages.fail_and_skip(conn, job.project_id, job.run_id, failed_stage, now, reason)
    # A terminal run never shows a running stage: any other stage still open (it should not be) is closed as well.
    for sid in stages.STAGE_IDS:
        stages.move(conn, job.project_id, job.run_id, sid, "skipped", now, "upstream_failed")


def abandon(conn: Connection, exhausted: leases.Exhausted, now: datetime) -> None:
    """Stop a job that has used every attempt: it leaves the queue, its run fails and its open stages fail with it.

    Run in the transaction that made the claim, so a job that will not run again cannot leave a run looking queued or a
    stage looking unfinished. The stage rows are closed through :mod:`tracex.modules.reviews.stages`, like every other
    write to them.
    """
    conn.execute(text("UPDATE jobs SET state='failed', lease_until=NULL WHERE id=:id"), {"id": exhausted.job_id})
    conn.execute(
        text("UPDATE review_runs SET state='failed', ended_at=:n, updated_at=:n WHERE id=:r AND ended_at IS NULL"),
        {"n": now, "r": exhausted.run_id})
    stages.fail_open(conn, exhausted.project_id, exhausted.run_id, now)


ORDINAL_CONSTRAINT = "uq_reports_project_date_ordinal"


def _unique_violation(exc: IntegrityError) -> str | None:
    """The constraint a unique violation named, or ``None`` when this is not one.

    The ordinal is taken as ``max+1`` under a project row lock, so the unique index on
    ``(project_id, report_date, ordinal)`` should never fire; if it does, a publish got past that lock (a deploy still
    running without it, or a writer that does not take it) and the honest answer is that two publishes raced for one
    number, not that something unexplained went wrong.
    """
    diag = getattr(getattr(exc, "orig", None), "diag", None)
    if diag is None or getattr(diag, "sqlstate", None) != "23505":
        return None
    name = diag.constraint_name
    return name if isinstance(name, str) else None


def failure_reason(exc: BaseException) -> str:
    """Public reason code for an exception. Only allowlisted codes come out; exception text never does."""
    if isinstance(exc, ArchiveRejected):
        return "archive_rejected"
    if isinstance(exc, IntegrityError) and _unique_violation(exc) == ORDINAL_CONSTRAINT:
        return "ordinal_conflict"
    return pub.reason_code(getattr(exc, "status", None) or getattr(exc, "code", None))


def tool_parallelism(requested: int, limits: Limits) -> int:
    """How many static-analysis tools one review may run at once.

    ``analyzer_tasks_per_review`` (ADR-016) is the most tools a review may run concurrently, and until now the value was
    held only by construction: the pipeline ran one tool at a time and nothing read it, so a caller passing a larger
    ``parallelism`` would have exceeded it. A caller may ask for less than the limit; it cannot ask for more.
    """
    return max(1, min(requested, limits.analyzer_tasks_per_review))


def process_job(
    engine: Engine, job: leases.ClaimedJob, store: ObjectStore, reg: Registry, limits: Limits, tool_root: Path,
    now: datetime, model_units: Sequence[ModelUnit] = (), specialists: SpecialistSeam | None = None,
    clock: Callable[[], datetime] | None = None,
    seam_for: Callable[[leases.ClaimedJob], SpecialistSeam | None] | None = None,
    parallelism: int = 1,
    tool_cache: bool = False,
) -> str:
    """Run the pipeline for a claimed job. Returns the final run state.

    ``specialists`` turns model analysis on (D5). Without it the specialist stage is skipped and validation is
    deterministic. ``seam_for`` is the production form of the same thing: the worker passes a callable that builds the
    seam from the connection this run pinned (``intelligence/orchestration/seam.py``), because the connection belongs
    to the run and cannot be known before the job is claimed. The two are one seam: a run is handed at most one, and
    ``specialists`` wins when a caller passes both, so the existing tests and any direct caller keep working.
    ``model_units`` is D6's recovery seam: when units are handed in, they run after the analysis stage through the
    orchestration runner, with one shared review budget whose accounting is restored from the durable usage rows of
    earlier attempts. ``clock`` is the wall clock the review's ``review_wall_seconds`` bound is read against; a caller
    that does not pass one has no elapsed time to measure, and the worker passes its own. ``parallelism`` is how many
    static-analysis tools may run at once; 1 is the serial baseline (``static_run``). ``tool_cache`` turns on the
    per-project cache of tool results (``tool_cache``, ADR-038); it is off unless the caller asks. A ``None`` job is
    refused with :class:`leases.StaleLease`: nothing was claimed, so there is no run to move and no stage to close.
    """
    if job is None:
        # A claim that answered nothing is not a job. Raised here rather than left to fail on `job.job_id` later: the
        # worker's loop already treats StaleLease as "this claim is not usable", and the caller then learns what it
        # was holding instead of reading an AttributeError from inside a transaction with nothing to close.
        raise leases.StaleLease("process_job needs a claimed job; the queue returned none")
    clock = clock or (lambda: now)
    parallelism = tool_parallelism(parallelism, limits)
    stage = "ingest"
    try:
        # Inside the try on purpose: a registry that fails validation is a fault of ours, and it has to end
        # the run as failed. Raised from outside, it escaped the worker's loop and the job came back for ever.
        # Building the seam is inside for the same reason: reading the run's connection is a database read, and a
        # read that fails has to end this attempt with a reason instead of escaping into the worker's loop.
        require_valid(reg)
        if specialists is None and seam_for is not None:
            specialists = seam_for(job)
        if specialists is not None:
            specialists.totals(limits)  # a seam asking for more than the review's limits is refused before any work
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
            # The bound is read from the run's own start, so a resumed attempt inherits the time already spent instead
            # of getting a fresh window: one review, one wall clock.
            started_at = c.execute(text("SELECT started_at FROM review_runs WHERE id=:r"), {"r": job.run_id}).scalar_one()
        deadline = None if started_at is None else started_at + timedelta(seconds=limits.review_wall_seconds)
        _require_within_wall_clock(deadline, clock)
        data = store.get(ctx.object_key, ctx.object_version)
        if hashlib.sha256(data).hexdigest() != ctx.digest:
            raise ToolFailure("artifact_digest_mismatch")
        with tempfile.TemporaryDirectory(prefix="tx-snap-") as td:
            # Extraction, indexing and planning are deterministic and local, so a resumed attempt rebuilds
            # them in memory instead of storing working state (Blueprint 04: working context is ephemeral).
            snap = extract_zip(data, Path(td) / "src", limits)
            index = index_snapshot(snap, limits.code_index_max_file_bytes)  # reads text only, executes nothing
            plan = plan_scan(reg, snap.files, snap.root, {str(m["specifier"]) for m in index.external_modules})
            with engine.begin() as c:
                leases.require_current(c, job)
                _check_not_cancelled(c, job)
                _stage(c, job, "ingest", "completed", now)
                _stage(c, job, "static_analysis", "running", now)
                checkpoint = recovery.committed(c, job, recovery.UNIT_STATIC_ANALYSIS)
            stage = "static_analysis"  # the stage a failure inside this block is recorded against

            def cancelled() -> bool:
                """Asked while a tool runs, so a cancel stops the analysis instead of waiting out its wall clock."""
                with engine.connect() as c:
                    state = c.execute(text("SELECT state FROM review_runs WHERE id=:r"),
                                      {"r": job.run_id}).scalar_one()
                return str(state) == "cancelled"

            tool_scanned: dict[str, list[str]] | None
            tool_configs: dict[str, str] | None
            if checkpoint is None:
                _require_within_wall_clock(deadline, clock)  # before the analyzers, the longest single piece of work
                provenance: dict[str, str] = {}  # tool id -> "hit" or "miss", only when the cache is on

                def run_one(tool_id: str, stop: Callable[[], bool]) -> ToolResult:
                    if stop():
                        raise ToolCancelled()
                    mode = reg.tools[tool_id].get("target_mode")
                    targets = plan.targets if mode == "explicit_files" else None
                    if mode == "lockfiles":
                        targets = sorted({path for cap_id, check in plan.capabilities.items()
                                          if reg.capabilities[cap_id]["tool_id"] == tool_id for path in check.eligible})
                    doc = (tool_cache_mod.inputs(reg, tool_id, project_id=job.project_id, artifact_digest=ctx.digest,
                                                 limits=limits, targets=targets,
                                                 checks=_rule_checks(reg, plan, tool_id))
                           if tool_cache else None)
                    if doc is not None:
                        hit = tool_cache_mod.lookup(engine, store, job.project_id, doc, clock())
                        if hit is not None:
                            provenance[tool_id] = "hit"
                            return hit
                    try:
                        with tempfile.TemporaryDirectory(prefix="tx-rules-") as rules:
                            covered = _rule_checks(reg, plan, tool_id)
                            result = run_registered_tool(
                                reg, tool_id, snap.root, tool_root, limits, targets=targets,
                                should_stop=stop, checks=covered,
                                rules_dir=assemble_rule_dir(reg, covered, Path(rules)))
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
                    results = run_tools(_tools_to_run(reg, snap.files), run_one, cancelled, parallelism)
                except ToolCancelled:
                    raise RunCancelled() from None
                scanned = {pth for res in results for pth in res.scanned_paths}
                tool_scanned = {res.tool_id: res.scanned_paths for res in results}
                tool_failures = {res.tool_id: res.failure_reason for res in results if res.failure_reason is not None}
                # Which config file each tool resolved, so the coverage record can say what shaped a verdict.
                tool_configs = {res.tool_id: res.config_path for res in results if res.config_path}
                tool_notes = sorted({n for res in results for n in res.notes})
                tool_notes += _unmapped_findings(results, reg)
                advisory_notes = _advisory_snapshot_notes(plan, tool_scanned.get("osv-scanner", []))
                _commit_tool_results(engine, job, reg, results, scanned, snap, plan, now, provenance, tool_notes,
                                     advisory_notes)
            else:
                # A committed unit is never re-executed: reload what the committed attempt stored, verified
                # against the checkpoint's digest. The tools do not run again on this attempt.
                (scanned, tool_notes, tool_scanned, tool_failures, tool_configs,
                 advisory_notes) = _resume_tool_results(engine, job, checkpoint)
            inventory_note = _inventory_note(snap)
            files = {f.path: f for f in snap.files}
            # The specialist stage consumes the committed static-analysis rows, whether this attempt committed
            # them or resumed from them: one input, so a resumed run analyses exactly what a fresh run would.
            with engine.connect() as c:
                known_obs = _publishable_observations(reg, plan, files, _tool_result_rows(c, job))
            no_files = _no_applicable_files(reg, snap, scanned, plan, index)
            with engine.begin() as c:
                leases.require_current(c, job)
                _check_not_cancelled(c, job)
                # The static stage is terminal as soon as its unit is committed or reloaded, on every path: a failure
                # later in the run can never leave it "running".
                _stage(c, job, "static_analysis", "skipped" if no_files else "completed", now,
                       "no_applicable_files" if no_files else "static_checks_failed" if tool_failures else None)
                _stage(c, job, "specialist_analysis", "running" if specialists else "skipped", now,
                       None if specialists else "model_not_configured")
            stage = "specialist_analysis"
            _require_within_wall_clock(deadline, clock)  # the model stages have budgets of their own; this is the envelope
            eligible = frozenset(pth for cp in plan.capabilities.values() for pth in cp.eligible)
            budget = _restored_budget(engine, job, limits) if (specialists is not None or model_units) else None
            stop = lambda: _is_cancelled(engine, job)  # noqa: E731
            spec = run_specialists(engine, job, specialists, budget, limits, reg=reg, plan=plan, snap_root=snap.root,
                                   files=files, index=index, known_obs=known_obs, now=now, should_stop=stop)
            if spec.cancelled:
                raise RunCancelled()
            with engine.begin() as c:
                leases.require_current(c, job)
                _check_not_cancelled(c, job)
                _stage(c, job, "specialist_analysis", spec.stage_state, now, spec.stage_reason)
                _stage(c, job, "validation", "running", now)
            stage = "validation"  # the policy, the reviewer and the model units run here: their failures belong to it
            analysis = validate(engine, job, specialists, budget, limits, spec, reg=reg, snap_root=snap.root, files=files,
                                index=index, known_obs=known_obs, now=now, should_stop=stop, eligible_paths=eligible)
            if analysis.cancelled:
                raise RunCancelled()
            outcomes = _run_model_units(engine, job, ctx.scope_id, model_units, budget, now)
            # Publication reads the snapshot: a finding's code block is proved against the bytes the scan ran on, so
            # the extracted directory has to outlive _publish. Returning from inside the context keeps that true and
            # changes nothing else about publication - the directory is removed when this call returns, as before.
            return _publish(engine, job, ctx, snap, reg, now, index, plan, analysis, inventory_note, scanned,
                            outcomes, model_enabled=specialists is not None, tool_notes=tool_notes,
                            tool_scanned=tool_scanned, tool_failures=tool_failures, advisory_notes=advisory_notes,
                            tool_configs=tool_configs)
    except RunCancelled:
        with engine.begin() as c:
            _finish_cancelled(c, job, now)
        return "cancelled"
    except leases.StaleLease:
        raise
    except Exception as exc:  # noqa: BLE001 - recorded as failed run with a safe reason code
        # The exception type and the tool's status say what failed. The tool's own detail is not logged: it is
        # a slice of the tool's stderr, which can quote the source it was reading (Blueprint 06, TEST-012). What is
        # logged beside the status is the runner's own numbers (exit code, signal, elapsed time, peak memory, memory
        # limit), which ToolFailure keeps as whole numbers only, so a failed run can be diagnosed without any text.
        log.error("run failed: %s status=%s tool=%s facts=%s words=%s", type(exc).__name__, getattr(exc, "status", ""),
                  getattr(exc, "tool", ""), getattr(exc, "facts", {}), getattr(exc, "words", {}), exc_info=True)
        if _is_a_cancel(exc) and _stop_asked_for(engine, job):
            # A stop that landed while this attempt was working ends the run cancelled when what was raised is the stop
            # itself: a tool cut off mid-run or a call cut short raises ``ToolCancelled`` or ``RunCancelled``, and that
            # is not a verdict on the review. Without this the same stop ended one run "failed:tool_failed" and the
            # next "cancelled", which is a race in the state the owner is shown. A failure of another kind is a verdict
            # even when a stop was recorded at the same moment, so it stays failed: a tool that crashed is not hidden
            # behind a cancel that arrived beside it.
            log.error("run cancelled instead: a stop was recorded and the exception is the stop")
            with engine.begin() as c:
                _finish_cancelled(c, job, now)
            return "cancelled"
        reason = failure_reason(exc)
        with engine.begin() as c:
            leases.require_current(c, job)
            if c.execute(text("UPDATE review_runs SET state='failed', ended_at=:n, updated_at=:n "
                              "WHERE id=:r AND ended_at IS NULL"), {"n": now, "r": job.run_id}).rowcount:
                _close_open_stages(c, job, now, stage, reason)
            leases.finish(c, job, "failed")
        return f"failed:{reason}"


def _is_cancelled(engine: Engine, job: leases.ClaimedJob) -> bool:
    with engine.connect() as c:
        return bool(c.execute(text("SELECT state FROM review_runs WHERE id=:r"), {"r": job.run_id}).scalar_one() == "cancelled")


def _is_a_cancel(exc: BaseException) -> bool:
    """Whether the exception is the run being stopped rather than the work failing.

    ``ToolCancelled`` is a tool the stop cut off, ``RunCancelled`` is a stage that saw the stop between its steps, and
    ``asyncio.CancelledError`` is the task itself being cancelled. Anything else is a failure and is reported as one.
    """
    return isinstance(exc, (ToolCancelled, RunCancelled, asyncio.CancelledError))


def _stop_asked_for(engine: Engine, job: leases.ClaimedJob) -> bool:
    """Whether the run's own row says cancelled. A read that fails is not a stop: the failure stands as it was."""
    try:
        return _is_cancelled(engine, job)
    except Exception:  # noqa: BLE001 - the exception being handled is the honest answer when this read fails too
        return False


def _known_observations(results, reg: Registry, plan: ScanPlan, files: dict[str, SnapshotFile]) -> list[dict[str, Any]]:  # type: ignore[no-untyped-def]
    """Registered, planned observations only; an unknown rule or a file the check did not cover is never published."""
    out: list[dict[str, Any]] = []
    for res, obs in ((tr, o) for tr in results for o in tr.observations):
        cap = next((x for x in reg.capabilities.values() if x["rule_id"] == obs["rule_id"] and x["tool_id"] == res.tool_id), None)
        if cap is None or obs["locator"]["path"] not in files:
            continue
        planned = plan.capabilities.get(cap["id"])
        if planned is not None and obs["locator"]["path"] not in planned.eligible:
            continue
        out.append({**obs, "weakness_id": cap["weakness_id"], "capability": cap, "tool_id": res.tool_id})
    return out


def assemble_rule_dir(reg: Registry, check_ids: Sequence[str], dest: Path, repo: Path | None = None) -> Path:
    """The rule directory one tool run receives: one folder per check, holding the rules that check owns.

    A check owns its rule files now (``engine/checks/<id>/rules/``), so a run gets exactly the rules it can use
    instead of a whole pack. The set comes from the plan, so the same applicable checks always produce the same
    directory, and a rule that changes is the only file that changes in it.
    """
    repo = repo or repo_root()
    dest.mkdir(parents=True, exist_ok=True)
    for check_id in sorted(set(check_ids)):
        cap = reg.capabilities.get(check_id)
        if cap is None:
            continue
        target = dest / check_id
        declared = cap.get("rules") or {}
        if declared:
            # A moved check declares every file it owns, config included, and the folder it sits in holds them. The
            # record is the list: whatever the check ships is what the run receives, so a config file reaches the tool
            # the same way a rule does instead of living in a directory that outlives the check.
            for name in sorted(declared):
                source = repo / "engine" / "checks" / check_id / "rules" / name
                if not source.is_file():
                    continue
                target.mkdir(exist_ok=True)
                shutil.copyfile(source, target / name)
            continue
        owned = [rule for rule in reg.rules.values() if rule.get("check") == check_id and not rule.get("builtin")]
        if not owned:  # a check that has not moved yet: the one rule file its record names
            rule = reg.rules.get(cap.get("rule_id") or "")
            owned = [] if rule is None or rule.get("builtin") else [rule]
        for rule in owned:
            target.mkdir(exist_ok=True)
            shutil.copyfile(repo / rule["file"], target / Path(rule["file"]).name)
    return dest


def _rule_checks(reg: Registry, plan: ScanPlan, tool_id: str) -> list[str]:
    """The checks whose rules this tool run needs: those the plan calls applicable, all of the tool's when none is."""
    applicable = [cid for cid, check in plan.capabilities.items()
                  if check.state == "applicable" and reg.capabilities[cid]["tool_id"] == tool_id]
    if applicable:
        return sorted(applicable)
    # Nothing applied, but the tool still runs (its other checks, or the source scan itself): give it the rules of
    # every check it runs, so a rule is never dropped from a run because the plan had nothing eligible for it.
    return sorted(cid for cid, cap in reg.capabilities.items() if cap["tool_id"] == tool_id)


def _tools_to_run(reg: Registry, files: list[SnapshotFile]) -> list[str]:
    """A tool runs when at least one of its capabilities has a file it could check; never run for nothing.

    The scan plan decides what each check reports. It must not decide whether a tool reads the tree at all: a
    capability whose files are there but whose dependency is not declared still leaves the scanner with work
    (its other checks, and the source scan itself). Selecting on the plan state instead skipped the source
    scan for any project without a manifest, which is a coverage loss, so selection is by file eligibility.
    """
    return sorted({cap["tool_id"] for cap in reg.capabilities.values() if eligible_files(cap, files)})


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
    root = repo_root() / "engine" / "advisories" / "osv-snapshot"
    manifests = {"CAP-WK-002-npm-lockfile": "SNAPSHOT.json", "CAP-WK-002-pypi-lockfile": "SNAPSHOT-PyPI.json"}
    scanned = set(scanned_paths)
    notes = []
    for check_id, filename in manifests.items():
        check = plan.capabilities.get(check_id)
        if check is None or not scanned.intersection(check.eligible):
            continue
        try:
            manifest = json.loads((root / filename).read_text(encoding="utf-8"))
            notes.append(f"{manifest['ecosystem']} advisory snapshot: {manifest['version']} "
                         f"(OSV export last modified {manifest['export_last_modified']}; SHA-256 {manifest['zip_sha256']})")
        except (OSError, ValueError, KeyError, TypeError):
            notes.append(f"{check_id}: advisory snapshot metadata was unavailable.")
    return notes


def _publishable_observations(reg: Registry, plan: ScanPlan, files: dict[str, SnapshotFile],
                              rows: list[Any]) -> list[dict[str, Any]]:
    """The observations that may be published: known rule, path inside the snapshot, eligible.

    Each row needs ``rule_id``, ``tool_id``, ``locator``, ``payload`` and ``tool_run_id``; committed
    rows also carry ``id``. The filter runs at commit time and again at publish time (fresh and
    resumed rows take the same path), so a registry or plan that changed between attempts can only
    narrow, never widen, what a report claims.
    """
    known: list[dict[str, Any]] = []
    for row in rows:
        cap = next((x for x in reg.capabilities.values()
                    if x["rule_id"] == row.rule_id and x["tool_id"] == row.tool_id), None)
        locator = dict(row.locator)
        if cap is None or locator["path"] not in files:
            continue  # unknown rule or path outside the snapshot: never publish
        planned = plan.capabilities.get(cap["id"])
        if planned is not None and locator["path"] not in planned.eligible:
            continue  # the check was not applicable to this file (excluded or not eligible): never publish
        known.append({"rule_id": row.rule_id, "locator": locator, "payload": dict(row.payload),
                      "weakness_id": cap["weakness_id"], "capability": cap, "tool_run": row.tool_run_id,
                      "tool_id": row.tool_id, "observation_id": getattr(row, "id", None),
                      "kind": row.kind or "rule_match",
                      **({"identity": row.identity} if row.identity else {})})
    return known


def _tool_result_rows(conn: Connection, job: leases.ClaimedJob) -> list[Any]:
    """Committed observations of the run, with the payload shape the publish filter expects."""
    rows = conn.execute(
        text("SELECT o.id, o.tool_run_id, o.rule_id, o.locator, o.normalized_payload, o.kind, t.tool_id "
             "FROM observations o JOIN tool_runs t ON t.project_id=o.project_id AND t.run_id=o.run_id "
             "AND t.id=o.tool_run_id WHERE o.project_id=:p AND o.run_id=:r ORDER BY o.created_at, o.id"),
        {"p": job.project_id, "r": job.run_id},
    ).all()
    return [_ObsRow(r.id, r.tool_run_id, r.rule_id, r.locator, r.tool_id,
                    {k: v for k, v in dict(r.normalized_payload).items() if k not in ("weakness_id", "identity")},
                    dict(r.normalized_payload).get("identity"), r.kind or "rule_match") for r in rows]


@dataclass(frozen=True)
class _ObsRow:
    """One observation in the shape ``_publishable_observations`` filters, committed or fresh."""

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


def _results_digest_rows(conn: Connection, job: leases.ClaimedJob) -> list[list[Any]]:
    """The canonical content of the committed static-analysis unit, for the checkpoint digest."""
    tool_rows = conn.execute(
        text("SELECT id, tool_id, tool_version, config_digest FROM tool_runs "
             "WHERE project_id=:p AND run_id=:r ORDER BY created_at, id"),
        {"p": job.project_id, "r": job.run_id},
    ).all()
    obs_rows = conn.execute(
        text("SELECT o.id, o.tool_run_id, o.rule_id, o.locator, o.normalized_payload, t.tool_id "
             "FROM observations o JOIN tool_runs t ON t.project_id=o.project_id AND t.run_id=o.run_id "
             "AND t.id=o.tool_run_id WHERE o.project_id=:p AND o.run_id=:r ORDER BY o.created_at, o.id"),
        {"p": job.project_id, "r": job.run_id},
    ).all()
    return (
        [[str(t.id), t.tool_id, t.tool_version, t.config_digest] for t in tool_rows]
        + [[str(o.id), str(o.tool_run_id), o.rule_id, dict(o.locator), dict(o.normalized_payload)] for o in obs_rows]
    )


def _commit_tool_results(engine: Engine, job: leases.ClaimedJob, reg: Registry, results: list[Any],
                         scanned: set[str], snap: Any, plan: ScanPlan, now: datetime,
                         provenance: dict[str, str] | None = None, tool_notes: list[str] | None = None,
                         advisory_notes: list[str] | None = None) -> None:
    """Commit the static-analysis unit: tool runs, publishable observations and the unit's checkpoint.

    One fenced transaction, so a crash either leaves the whole unit committed (the next attempt resumes
    from it and the tools never run twice) or leaves nothing (the next attempt runs the tools again).
    The checkpoint payload carries the scanned-path set, the one product of the tool runs that has no
    table of its own and that coverage needs on resume.
    """
    files = {f.path: f for f in snap.files}
    with engine.begin() as c:
        leases.require_current(c, job)
        _check_not_cancelled(c, job)
        stage = c.execute(text("SELECT id FROM stage_runs WHERE project_id=:p AND run_id=:r AND stage_id='static_analysis'"),
                          {"p": job.project_id, "r": job.run_id}).scalar_one()
        scope = c.execute(text("SELECT id FROM run_scopes WHERE project_id=:p AND run_id=:r"),
                          {"p": job.project_id, "r": job.run_id}).scalar_one()
        for res in results:
            # The config digest is the tool plus every check this run can report on, each by its own digest (C2): a
            # check owns its rules, so a run is identified by its checks rather than by the folder they used to share.
            # It is written for provenance and no endpoint reads it back yet; the run manifest read that will
            # (blueprint 03, "immutable") belongs to a later stage, so the column is recorded here rather than dropped.
            checks_here = [cid for cid, plan_entry in plan.capabilities.items()
                           if reg.capabilities.get(cid, {}).get("tool_id") == res.tool_id]
            tool_run_id = c.execute(
                text("INSERT INTO tool_runs(project_id,run_id,stage_run_id,tool_id,tool_version,config_digest,state) "
                     "VALUES (:p,:r,:s,:t,:v,:cd,:state) RETURNING id"),
                {"p": job.project_id, "r": job.run_id, "s": stage, "t": res.tool_id, "v": res.tool_version,
                 "cd": config_digest(reg, res.tool_id, checks_here), "state": "failed" if res.failure_reason else "completed"}).scalar_one()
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
            fresh = [_ObsRow(None, tool_run_id, o["rule_id"], o["locator"], res.tool_id, dict(o.get("payload", {})),
                             o.get("identity"), o.get("kind") or "rule_match")
                     for o in res.observations]
            for obs in _publishable_observations(reg, plan, files, fresh):
                c.execute(
                    text("INSERT INTO observations(project_id,run_id,scope_id,tool_run_id,kind,rule_id,locator,"
                         "normalized_payload) VALUES (:p,:r,:s,:t,:k,:rule,CAST(:loc AS jsonb),"
                         "CAST(:pl AS jsonb))"),
                    {"p": job.project_id, "r": job.run_id, "s": scope, "t": tool_run_id, "k": obs["kind"],
                     "rule": obs["rule_id"],
                     "loc": json.dumps(obs["locator"]),
                     # a dependency advisory's identity is persisted so a resumed attempt clusters it the same way
                     "pl": json.dumps({"weakness_id": obs["weakness_id"], **obs["payload"],
                                       **({"identity": obs["identity"]} if obs.get("identity") else {})})})
        recovery.write(c, job, recovery.UNIT_STATIC_ANALYSIS,
                       recovery.digest_of(_results_digest_rows(c, job)),
                       {"scanned": sorted(scanned), "tool_notes": list(tool_notes or []),
                        "advisory_notes": list(advisory_notes or []),
                        "tool_scanned": {res.tool_id: res.scanned_paths for res in results},
                        "tool_configs": {res.tool_id: res.config_path for res in results if res.config_path},
                        "tool_failures": {res.tool_id: res.failure_reason for res in results if res.failure_reason}})


def _resume_tool_results(engine: Engine, job: leases.ClaimedJob, checkpoint: Checkpoint
                         ) -> tuple[set[str], list[str], dict[str, list[str]] | None, dict[str, str],
                                    dict[str, str], list[str]]:
    """Reload a committed static-analysis unit instead of re-running it. The tools are not executed."""
    with engine.begin() as c:
        leases.require_current(c, job)
        recovery.verify(checkpoint, _results_digest_rows(c, job))
    payload = checkpoint.payload or {}
    return (set(payload.get("scanned", [])), list(payload.get("tool_notes", [])),
            payload.get("tool_scanned"), payload.get("tool_failures", {}), payload.get("tool_configs", {}),
            list(payload.get("advisory_notes", [])))


def _restored_budget(engine: Engine, job: leases.ClaimedJob, limits: Limits) -> SharedReviewBudget:
    """The review's one budget, seeded from what earlier attempts of the run durably spent (H1, M9).

    The budget itself lives in ``review_budgets`` and ``model_requests``, so the ceilings and the
    duplicate guard hold across processes and not only inside this one; see
    :class:`tracex.intelligence.models.budget.SharedReviewBudget`.

    Built from ``limits.model_calls_per_review`` and ``limits.total_tokens_per_review`` and nothing a caller supplies.
    The ``model_usage`` rows are the account of dispatched calls (one row per call). Three things on top of them keep
    a crash from refunding spend: an agent row whose recorded usage is higher than its rows (a usage write that
    failed) is taken at the higher number; an agent row left open by a dead generation with no usage row at all is
    presumed to have dispatched one call, charged at its recorded token reserve; and the hard-stop flag an earlier
    attempt recorded is set again. A crash after a repair call of a task whose first call did write a row is not
    detectable and is documented as a gap.
    """
    budget = SharedReviewBudget(engine, job.project_id, job.run_id, job.attempt,
                               limits.model_calls_per_review, limits.total_tokens_per_review,
                               lease=(job.job_id, job.generation))
    with engine.begin() as c:
        tot = c.execute(
            text("SELECT count(*), COALESCE(sum(charged_tokens),0), COALESCE(sum(cost),0), count(cost) "
                 "FROM model_usage WHERE project_id=:p AND run_id=:r"), {"p": job.project_id, "r": job.run_id}).one()
        rows = c.execute(
            text("SELECT ar.state, ar.budget, ar.usage, count(m.id) AS n, COALESCE(sum(m.charged_tokens),0) AS tok "
                 "FROM agent_runs ar LEFT JOIN model_usage m ON m.agent_run_id=ar.id "
                 "WHERE ar.project_id=:p AND ar.run_id=:r GROUP BY ar.id"), {"p": job.project_id, "r": job.run_id}).all()
    calls, tokens, stopped = int(tot[0]), int(tot[1]), False
    for r in rows:
        usage, plan = dict(r.usage or {}), dict(r.budget or {})
        stopped = stopped or bool(usage.get("budget_stopped"))
        calls += max(0, int(usage.get("attempt_calls", usage.get("model_calls", 0)) or 0) - int(r.n))
        tokens += max(0, int(usage.get("attempt_tokens", usage.get("charged_tokens", 0)) or 0) - int(r.tok))
        if r.state in ("queued", "running") and int(r.n) == 0:
            calls += 1
            tokens += int(plan.get("restore_tokens", 0))
    if calls or tokens or stopped:
        budget.restore(calls, tokens, Decimal(str(tot[2])) if tot[3] else None, int(tot[3]), stopped=stopped)
    return budget


def _no_applicable_files(reg: Registry, snap: Any, scanned: set[str], plan: ScanPlan, index: CodeIndex) -> bool:
    """True when nothing had anything to run on: every registered check was not applicable or declared its own skip."""
    records = compute_coverage(reg.capabilities, snap.files, scanned, plan, {str(m["specifier"]) for m in index.external_modules})
    return all(rec.state == "not_applicable" or rec.declared for rec in records if not rec.check_id.startswith("framework:"))


def _run_model_units(engine: Engine, job: leases.ClaimedJob, scope_id: Any, model_units: Sequence[ModelUnit],
                     budget: ReviewBudget | None, now: datetime) -> list[UnitOutcome]:
    """Dispatch the run's model units in order, sharing the review's one budget with the specialist path.

    The budget was restored from this run's durable usage before the first dispatch, so a resumed attempt cannot
    spend again what a crashed attempt already charged.
    """
    if not model_units or budget is None:
        return []
    return [orchestration.run_model_unit(engine, job, scope_id, unit, budget, now) for unit in model_units]


def _unmapped_findings(results: list[Any], reg: Registry) -> list[str]:
    """One line per tool that reported findings no registered capability owns: the count and the check ids.

    A tool with bundled checks finds things we have no capability for, and the registry boundary drops those
    observations. Dropping them silently would leave the run reading complete while the tool saw something the report
    does not print, so the run says so: how many, and which checks. Nothing else about them is disclosed, because an
    unregistered check has no reviewed weakness record, no severity policy and no remediation behind it.
    """
    lines: list[str] = []
    for res in results:
        registered = {cap["rule_id"] for cap in reg.capabilities.values() if cap.get("tool_id") == res.tool_id}
        stray = [o for o in res.observations if o.get("rule_id") not in registered]
        if not stray:
            continue
        ids = sorted({str((o.get("payload") or {}).get("check") or o.get("rule_id")) for o in stray})
        lines.append(f"{res.tool_id} reported {len(stray)} finding(s) outside registered capabilities "
                     f"({', '.join(ids)}); they are not published, and nothing about them is reviewed")
    return lines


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


def _publish(engine, job, ctx, snap, reg: Registry, now: datetime, index: CodeIndex,  # type: ignore[no-untyped-def]
             plan: ScanPlan, analysis: Analysis, inventory_note: str | None, scanned: set[str],
             outcomes: list[UnitOutcome], model_enabled: bool = False, tool_notes: list[str] | None = None,
             tool_scanned: dict[str, list[str]] | None = None, tool_failures: dict[str, str] | None = None,
             advisory_notes: list[str] | None = None, tool_configs: dict[str, str] | None = None) -> str:
    tool_notes = tool_notes or []
    p, r, scope = job.project_id, job.run_id, ctx.scope_id
    with engine.begin() as c:
        # Publication is the one transaction that runs long by design: one statement per finding. Its bound is wider
        # than the connection default for that reason, and transaction-local, so nothing else inherits it (ADR-035).
        widen_statement_timeout(c, PUBLISH_STATEMENT_TIMEOUT_MS)
        leases.require_current(c, job)
        _check_not_cancelled(c, job)  # last check before publication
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
        unit_rows: list[Any] = []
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
        _stage(c, job, "validation", "completed", now)
        # An agent row still open now belongs to a dead generation; a published run shows none of them as running (H2).
        c.execute(text("UPDATE agent_runs SET state='failed', reason='internal_error', ended_at=:n, updated_at=:n "
                       "WHERE project_id=:p AND run_id=:r AND state IN ('queued','running')"), {"n": now, "p": p, "r": r})
        _stage(c, job, "report", "completed", now)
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
        payload = {"schema_version": REPORT_SCHEMA, "run_id": str(r), "scan_id": str(scan_id),
                   # Recorded now, so a report renders the names it was scanned under even after a rename.
                   "project": {"id": str(p), "name": project_name},
                   "asset": {"id": str(ctx.asset_id), "identifier": asset_name},
                   "status": "partial" if partial else "completed", "generated_at": now.isoformat(),
                   "snapshot_digest": snap.normalized_digest,
                   # The artifact version this run read, so a scan can be tied to the exact source version it reviewed.
                   # The normalized digest alone does not do it: inventory rows are keyed by artifact version, and two
                   # uploads can normalize to the same digest. It is written here, from the version this attempt opened,
                   # rather than derived from the asset later, where a newer upload would silently repoint it.
                   "artifact_version_id": str(ctx.av_id),
                   "scopes": [{"scope_id": str(scope), "asset_id": str(ctx.asset_id), "perspective": "source"}],
                   "findings": sorted(occurrences, key=lambda o: (o["weakness_id"], o["locator"]["path"],
                                                                  o["locator"].get("start_line", 0), o["fingerprint"])),
                   "coverage": {"counts": dict(sorted(counts.items())),
                                "records": sorted(coverage_records, key=lambda x: x["check_id"])},
                   "not_applicable": inapplicable,
                   "exclusions": plan.exclusions + list(snap.exclusions),
                   "comparison": comparison,
                   "limitations": limitations, "partial": partial, "code_index": index.summary(),
                   "manifest": manifest_ref}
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
        payload["fallbacks"] = sorted(fallbacks, key=lambda f: f["unit"])
        payload["model"] = _model_summary(c, p, r)
        body = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(body.encode()).hexdigest()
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
        _set_run(c, job, "partial" if partial else "completed", now, terminal=True)
        leases.finish(c, job, "succeeded")
    return "partial" if partial else "completed"
