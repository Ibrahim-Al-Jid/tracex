"""The driver: claim a job, move its stages, and hand each stage to the module that does it.

Five stages, in order: ingest, static analysis, specialist analysis, validation, then publication. Static analysis
runs the registered analyzers, deterministically; the specialist stage asks the models the scan pinned for what the
deterministic layer cannot decide; validation applies the policy to what came back and sends its candidates to the
reviewer; publication writes the report. A scan that pinned no connection stops after static analysis and says so, so
its deterministic findings stand without a model call. No stage assumes a particular tool, rule or catalogue size:
those come from the registry and the plan this run resolved.

Every write that belongs to the job is fenced by ``leases.require_current`` and the run is re-checked for cancellation
before publication. Evidence stores locators and digests, never source snippets.

D6 added persisted activity and partial recovery on top of the spike flow: the static-analysis unit
commits its tool runs and observations with an immutable checkpoint, a reclaimed job resumes from
committed checkpoints instead of re-running the tools, and the published report's coverage says exactly
what ran, including the checks that did not.

The five stages themselves live in :mod:`tracex.engine.stages`: ``ingest`` fetches, extracts and plans the snapshot,
``static`` runs the tools or reloads what a committed attempt already ran, ``specialist`` and ``validation`` do the model
work and the policy, and ``publish`` writes the report. What is left here is the run's own lifecycle - the claim, the
stage rows, the wall clock, and the reason a run ended as it did - so a stage module can be read without the claim
protocol around it.
"""

from __future__ import annotations

import asyncio
import logging
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import NoResultFound

from tracex.core.limits import Limits
from tracex.core.stop import StopSignal
from tracex.deterministic.catalog import Registry, require_valid
from tracex.deterministic.dispatch.failure import ToolCancelled
from tracex.engine import checkpoints, recovery
from tracex.engine.recovery import RunCancelled
from tracex.engine.stages import failure_reason, ingest, publish, specialist
from tracex.engine.stages import static as static_stage
from tracex.engine.stages import validation as validation_stage
from tracex.engine.stages.publish import Publication
from tracex.engine.state import close_open_agents
from tracex.infrastructure.jobs import leases
from tracex.infrastructure.storage.objects import ObjectStore
from tracex.modules.reviews import declared_observations, runs
from tracex.modules.reviews import stages as stage_rows
from tracex.seam import AgentSide, ReviewBudget, SpecialistSeam, WallClockExceeded, agent_side

log = logging.getLogger(__name__)


def _require_within_wall_clock(deadline: datetime | None, clock: Callable[[], datetime]) -> None:
    """Stop before the next piece of work when the review's wall clock is spent.

    Checked between stages rather than inside a tool: the analyzer already has its own timeout, and this bound is the
    envelope around the whole review, including the stages that run no tool.
    """
    if deadline is not None and clock() > deadline:
        raise WallClockExceeded()

def _bind_wall_clock(specialists: SpecialistSeam | None, deadline: datetime | None,
                     clock: Callable[[], datetime]) -> None:
    """Point the seam's clock at the review's deadline, so the model calls read the bound the run actually has.

    The seam is built before the pipeline knows when the run started, and every dispatch asks this clock rather than
    carrying a deadline of its own. A run with no start has no deadline and nothing is bound.
    """
    if specialists is None or specialists.wall_clock is None or deadline is None:
        return
    bound = deadline
    specialists.wall_clock.bind(lambda: (bound - clock()).total_seconds())


def _finish_cancelled(conn: Connection, job: leases.ClaimedJob, now: datetime) -> None:
    """Make the run row terminal as cancelled, close its open stages and close the job.

    The run row is written here because a run can end cancelled without the owner's stop having written it: a tool that
    a failing sibling stopped raises ``ToolCancelled``, which reaches this handler while the run row still says
    running. It used to be closed through the job and the stages only, so the run stayed ``running`` with no report and
    nothing recorded why it stopped. A run that already ended is left as it is.
    """
    runs.mark_cancelled(conn, job.run_id, now)
    _close_open_stages(conn, job, now, None, None)
    leases.finish(conn, job, "cancelled")

def _set_run(conn: Connection, job: leases.ClaimedJob, state: str, now: datetime, terminal: bool = False) -> None:
    """The run row's own two writes, through the module that owns it: a start, or a terminal ending."""
    if terminal:
        runs.finish(conn, job.run_id, state, now)
    else:
        runs.start(conn, job.run_id, now)

def _stage(conn: Connection, job: leases.ClaimedJob, stage_id: str, state: str, now: datetime,
           reason: str | None = None) -> None:
    """Move one stage row, through the module that owns every write to stage_runs."""
    stage_rows.move(conn, job.project_id, job.run_id, stage_id, state, now, reason)

def _ensure_stages(conn: Connection, job: leases.ClaimedJob) -> None:
    """Scans created before stage rows existed (or by tests that insert runs directly) get their queued stages here."""
    stage_rows.ensure(conn, job.project_id, job.run_id)

def _close_open_stages(conn: Connection, job: leases.ClaimedJob, now: datetime, failed_stage: str | None,
                       reason: str | None) -> None:
    """On failure the current stage is failed and every later stage skipped; on cancel all open ones are cancelled."""
    # an agent still running when the run ends never stays "running": failed on a failure, cancelled on a cancel
    close_open_agents(conn, job.project_id, job.run_id,
                      state="cancelled" if failed_stage is None else "failed",
                      reason=None if failed_stage is None else reason, now=now)
    if failed_stage is None:
        stage_rows.cancel_open(conn, job.project_id, job.run_id, now)
        return
    stage_rows.fail_and_skip(conn, job.project_id, job.run_id, failed_stage, now, reason)
    # A terminal run never shows a running stage: any other stage still open (it should not be) is closed as well.
    stage_rows.skip_open(conn, job.project_id, job.run_id, now, "upstream_failed")

def abandon(conn: Connection, exhausted: leases.Exhausted, now: datetime) -> None:
    """Stop a job that has used every attempt: it leaves the queue, its run fails and its open stages fail with it.

    Run in the transaction that made the claim, so a job that will not run again cannot leave a run looking queued or a
    stage looking unfinished. The stage rows are closed through :mod:`tracex.modules.reviews.stages`, like every other
    write to them.
    """
    leases.fail_by_id(conn, exhausted.job_id)
    runs.mark_failed(conn, exhausted.run_id, now)
    stage_rows.fail_open(conn, exhausted.project_id, exhausted.run_id, now)

def tool_parallelism(requested: int, limits: Limits) -> int:
    """How many static-analysis tools one review may run at once.

    ``analyzer_tasks_per_review`` (ADR-016) is the most tools a review may run concurrently, and until now the value was
    held only by construction: the pipeline ran one tool at a time and nothing read it, so a caller passing a larger
    ``parallelism`` would have exceeded it. A caller may ask for less than the limit; it cannot ask for more.
    """
    return max(1, min(requested, limits.analyzer_tasks_per_review))

@dataclass(frozen=True, kw_only=True)
class Attempt:
    """One worker's pass at one claimed job.

    The seven things an attempt cannot start without - where the database is, whose claim this is, where objects and
    rules live, and when it began - were the first seven of fourteen positional parameters, and every caller passed the
    same seven in the same order. They are named here instead, so a call site says what each one is and the pipeline's
    signature says what an attempt needs rather than how many things it happens to touch.
    """

    engine: Engine
    job: leases.ClaimedJob
    store: ObjectStore
    reg: Registry
    limits: Limits
    tool_root: Path
    now: datetime
    specialists: SpecialistSeam | None = None
    #: The agent side this attempt uses. ``None`` takes the one the composition root installed.
    side: AgentSide | None = None
    clock: Callable[[], datetime] | None = None
    seam_for: Callable[[leases.ClaimedJob], SpecialistSeam | None] | None = None
    parallelism: int = 1
    tool_cache: bool = False
    should_stop: Callable[[], bool] | None = None
    stop: StopSignal | None = None
def process_job(attempt: Attempt) -> str:
    """Run the pipeline for a claimed job. Returns the final run state.

    ``specialists`` turns model analysis on (D5). Without it the specialist stage is skipped and validation is
    deterministic. ``seam_for`` is the production form of the same thing: the worker passes a callable that builds the
    seam from the connection this run pinned (``seam.py``), because the connection belongs
    to the run and cannot be known before the job is claimed. The two are one seam: a run is handed at most one, and
    ``specialists`` wins when a caller passes both, so the existing tests and any direct caller keep working.
    ``clock`` is the wall clock the review's ``review_wall_seconds`` bound is read against; a caller
    that does not pass one has no elapsed time to measure, and the worker passes its own. ``parallelism`` is how many
    static-analysis tools may run at once; 1 is the serial baseline (``engine.stages.static``). ``tool_cache`` turns on the
    per-project cache of tool results (``tool_cache``, ADR-038). The worker passes ``Settings.tool_cache_enabled``, which
    is on by default; a caller that builds an ``Attempt`` and does not pass it gets False, a cold run. A ``None`` job is
    refused with :class:`leases.StaleLease`: nothing was claimed, so there is no run to move and no stage to close.

    The work of each stage is in :mod:`tracex.engine.stages`; what stays here is the run's own lifecycle - the claim, the
    stage rows, the wall clock and the reason a run ended as it did - so a stage module can be read without the claim
    protocol around it.
    """
    # The names the body was written with, so the signature above is the only thing that changed.
    engine, job, store, reg, limits, tool_root, now = (
        attempt.engine, attempt.job, attempt.store, attempt.reg, attempt.limits, attempt.tool_root, attempt.now)
    specialists, clock = attempt.specialists, attempt.clock
    side = attempt.side or agent_side()
    seam_for, parallelism, tool_cache = attempt.seam_for, attempt.parallelism, attempt.tool_cache
    should_stop = attempt.should_stop

    if job is None:
        # A claim that answered nothing is not a job. Raised here rather than left to fail on `job.job_id` later: the
        # worker's loop already treats StaleLease as "this claim is not usable", and the caller then learns what it
        # was holding instead of reading an AttributeError from inside a transaction with nothing to close.
        raise leases.StaleLease("process_job needs a claimed job; the queue returned none")
    # Every run, stage and report row this attempt writes is stamped from the attempt clock, read when the row is
    # written, not from the moment the job was claimed: a review that ran for an hour used to record every stage as
    # starting at the claim (ERR-16). A caller that passes no clock keeps the fixed `now` it always had.
    clock = clock or (lambda: now)
    parallelism = tool_parallelism(parallelism, limits)
    watch = _stop_watch(attempt.stop, engine, job).start()
    stop_signal = watch.signal
    stage = stage_rows.INGEST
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
            runs.require_not_cancelled(c, job.run_id)
            _set_run(c, job, "running", clock())
            _ensure_stages(c, job)
            _stage(c, job, stage_rows.INGEST, "running", clock())
            scope = runs.pinned_scope(c, job.run_id)
            # The bound is read from the run's own start, so a resumed attempt inherits the time already spent instead
            # of getting a fresh window: one review, one wall clock.
            started_at = runs.started_at(c, job.run_id)
        deadline = None if started_at is None else started_at + timedelta(seconds=limits.review_wall_seconds)
        _bind_wall_clock(specialists, deadline, clock)
        _require_within_wall_clock(deadline, clock)
        with tempfile.TemporaryDirectory(prefix="tx-snap-") as td:
            # Extraction, indexing and planning are deterministic and local, so a resumed attempt rebuilds
            # them in memory instead of storing working state (Blueprint 04: working context is ephemeral).
            snap = ingest.load_snapshot(store, scope, limits, Path(td))
            index = ingest.build_index(snap, limits)  # reads text only, executes nothing
            plan = ingest.build_plan(reg, snap, index)
            with engine.begin() as c:
                leases.require_current(c, job)
                runs.require_not_cancelled(c, job.run_id)
                _stage(c, job, stage_rows.INGEST, "completed", clock())
                _stage(c, job, stage_rows.STATIC_ANALYSIS, "running", clock())
                checkpoint = recovery.committed(c, job, recovery.UNIT_STATIC_ANALYSIS)
            stage = stage_rows.STATIC_ANALYSIS  # the stage a failure inside this block is recorded against

            def cancelled() -> bool:
                """Asked while a tool runs, so a cancel stops the analysis instead of waiting out its wall clock.

                A memory read of the run's signal: the tool path used to open a connection per poll, and the answer it
                wanted is the one the worker's heartbeat already fetched.
                """
                _require_claim(should_stop)
                return stop_signal.stopped

            if checkpoint is None:
                _require_within_wall_clock(deadline, clock)  # before the analyzers, the longest single piece of work
            static = static_stage.run(engine, job, store, scope, reg=reg, limits=limits, plan=plan, snap=snap,
                                      index=index, tool_root=tool_root, parallelism=parallelism, tool_cache=tool_cache,
                                      checkpoint=checkpoint, cancelled=cancelled, now=clock(), clock=clock)
            scanned, tool_notes = static.scanned, static.tool_notes
            tool_scanned, tool_failures, tool_configs = static.tool_scanned, static.tool_failures, static.tool_configs
            advisory_notes, inventory_note = static.advisory_notes, static.inventory_note
            unclaimed = static.unclaimed
            unreported = static.unreported
            penalised = static.penalised
            incomplete_reporting = static.incomplete_reporting
            files = {f.path: f for f in snap.files}
            # The specialist stage consumes the committed static-analysis rows, whether this attempt committed
            # them or resumed from them: one input, so a resumed run analyses exactly what a fresh run would.
            with engine.connect() as c:
                known_obs = checkpoints.publishable_observations(reg, plan, files, checkpoints.result_rows(c, job))
                # The declarations the review was created with, read before the dispatch and not reconstructed after
                # it: the Analysis Lead can only route what it is given, so a policy that is not in this list is a
                # policy no agent can be assigned. Built only when there is a dispatch to carry it into.
                declared = (declared_observations.dispatch_entries(c, project_id=job.project_id, scope_id=scope.scope_id)
                            if specialists is not None else [])
            with engine.begin() as c:
                leases.require_current(c, job)
                runs.require_not_cancelled(c, job.run_id)
                # The static stage is terminal as soon as its unit is committed or reloaded, on every path: a failure
                # later in the run can never leave it "running".
                _stage(c, job, stage_rows.STATIC_ANALYSIS, "skipped" if static.no_files else "completed", clock(),
                       "no_applicable_files" if static.no_files else "static_checks_failed" if tool_failures else None)
                _stage(c, job, stage_rows.SPECIALIST_ANALYSIS, "running" if specialists else "skipped", clock(),
                       None if specialists else "model_not_configured")
            stage = stage_rows.SPECIALIST_ANALYSIS
            _require_claim(should_stop)  # a claim lost during the static stage stops before the model work starts
            _require_within_wall_clock(deadline, clock)  # the model stages have budgets of their own; this is the envelope
            eligible = frozenset(pth for cp in plan.capabilities.values() for pth in cp.eligible)
            budget = _restored_budget(engine, job, limits, side) if specialists is not None else None
            # The dispatch input is the static observations plus the declarations. Validation is given the static ones
            # alone: a declaration has no position in the snapshot, so it is not a finding and nothing clusters it.
            spec = specialist.run_specialists(engine, job, specialists, budget, limits, side=side, reg=reg, plan=plan,
                                              snap_root=snap.root, files=files, index=index,
                                              known_obs=[*declared, *known_obs], now=clock(), stop=stop_signal)
            if spec.cancelled:
                raise RunCancelled()
            with engine.begin() as c:
                leases.require_current(c, job)
                runs.require_not_cancelled(c, job.run_id)
                _stage(c, job, stage_rows.SPECIALIST_ANALYSIS, spec.stage_state, clock(), spec.stage_reason)
                _stage(c, job, stage_rows.VALIDATION, "running", clock())
            stage = stage_rows.VALIDATION  # the policy and the reviewer run here: their failures belong to it
            analysis = validation_stage.validate(engine, job, specialists, budget, limits, spec, side=side, reg=reg,
                                                 snap_root=snap.root, files=files, index=index, known_obs=known_obs,
                                                 now=clock(), stop=stop_signal, eligible_paths=eligible, clock=clock)
            if analysis.cancelled:
                raise RunCancelled()
            # Publication reads the snapshot: a finding's code block is proved against the bytes the scan ran on, so
            # the extracted directory has to outlive the publish call. Returning from inside the context keeps that true
            # and changes nothing else about publication - the directory is removed when this call returns, as before.
            _require_claim(should_stop)  # nothing is published on behalf of a claim somebody else now holds
            return _publish(engine, job, Publication(
                ctx=scope, snap=snap, reg=reg, now=clock(), index=index, plan=plan, analysis=analysis,
                store=store,
                inventory_note=inventory_note, scanned=scanned,
                model_enabled=specialists is not None, tool_notes=tool_notes,
                tool_scanned=tool_scanned, tool_failures=tool_failures, advisory_notes=advisory_notes,
                tool_configs=tool_configs, unclaimed=unclaimed, unreported=unreported, penalised=penalised,
                incomplete_reporting=incomplete_reporting))
    except RunCancelled:
        with engine.begin() as c:
            _finish_cancelled(c, job, clock())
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
                _finish_cancelled(c, job, clock())
            return "cancelled"
        reason = failure_reason(exc)
        with engine.begin() as c:
            leases.require_current(c, job)
            if runs.mark_failed(c, job.run_id, clock()):
                _close_open_stages(c, job, clock(), stage, reason)
            leases.finish(c, job, "failed")
        return f"failed:{reason}"
    finally:
        # Every way out of the attempt ends the watcher it started, the exception paths included: a thread that reads a
        # run nobody will finish has no end of its own.
        watch.close()

def _require_claim(should_stop: Callable[[], bool] | None) -> None:
    """Refuse to go on with work whose result nobody will accept.

    The worker sets ``should_stop`` when its heartbeat finds the claim gone. Every write of such an attempt is already
    refused by the fence, so carrying on only burns the analyzer's time while the worker that reclaimed the job runs
    the same review again. Stopping here ends the attempt the way it ends today, with a ``StaleLease`` and nothing
    written: what the attempt leaves behind is what it had already committed, which is what the next owner finds.
    """
    if should_stop is not None and should_stop():
        raise leases.StaleLease("the claim was lost while this attempt was working")

def is_cancelled(c: Connection, job: leases.ClaimedJob) -> bool:
    """Whether the run's own row says cancelled. One statement, on a connection the caller already holds."""
    return runs.is_cancelled(c, job.run_id)

def _is_cancelled(engine: Engine, job: leases.ClaimedJob) -> bool:
    with engine.connect() as c:
        return is_cancelled(c, job)

#: How often a caller that supplied no stop signal has the run's row read for it. The worker supplies one, so this
#: cadence is the fallback for a test, a tool or a replay, and never the production path.
STOP_CHECK_SECONDS = 1.0

#: The cadence the fallback watcher backs off to while its reads are failing, and the cap on how often it says so. A
#: database that has gone away - which is the normal end of a test that leaves a run unfinished - used to cost one
#: full traceback a second for the life of the process, per watcher, and a shard of tests leaves many.
STOP_CHECK_MAX_SECONDS = 30.0
STOP_CHECK_FAILURE_LOG_SECONDS = 60.0

#: How long the owner waits for the watcher to leave before going on without it. The thread wakes on the signal at
#: once, so this is only reached when it is inside a read that is not answering, and waiting a moment is better than
#: leaving the thread to poll: it is a daemon, so a straggler can never hold the process open either way.
STOP_WATCH_JOIN_SECONDS = 5.0


class _StopWatch:
    """The thread that fills a run's stop signal when the caller supplied none, and the owner that ends it.

    The worker passes its own signal, set by the lease heartbeat: that thread already reads and writes the database on
    a timer, so a cancel costs it one statement and no stage queries at all. A caller that passes none gets the same
    signal filled by a thread here, which is the cadence the model-call watcher used to poll at.

    That thread needs an owner, because it ends when the *run* ends and the attempt can end first. A run whose row is
    gone, whose database was dropped under it, or whose attempt raised never reaches a terminal state, and a thread
    watching it reads and logs for the life of the process. One shard of tests carried 155 of them, each opening a
    connection a second to a database that no longer existed, and the flood starved the server a real query was using
    until that query hit its timeout. So the attempt closes its watch in a ``finally``, which runs on every way out of
    it, and the thread is a daemon as well: a caller that closes nothing still lets the interpreter exit, because the
    alternative to a leaked thread must never be a process that will not die.

    The watcher asks whether the run has ended, not whether it has started: it stops the signal on a terminal state and
    on nothing else. Reading "not running" as "stopped" cancelled every run a caller started without a signal, because a
    scan's row is ``queued`` when the attempt begins and only becomes ``running`` a few statements later, inside the
    attempt. The worker passes its own signal, so production never took that path; every test did.
    """

    def __init__(self, signal: StopSignal | None, engine: Engine, job: leases.ClaimedJob) -> None:
        self.signal = signal if signal is not None else StopSignal()
        self._own = signal is None
        self._engine, self._job = engine, job
        self._thread: threading.Thread | None = None

    def start(self) -> _StopWatch:
        """Start the watcher, unless the caller supplied a signal: their own thread already fills it."""
        if self._own:
            self._thread = threading.Thread(target=self._watch, name="run-stop-watcher", daemon=True)
            self._thread.start()
        return self

    def close(self) -> None:
        """Stop the watch and wait for the thread to leave. Idempotent, and a no-op for a supplied signal."""
        thread, self._thread = self._thread, None
        if thread is None:
            return
        self.signal.stop()
        thread.join(timeout=STOP_WATCH_JOIN_SECONDS)

    def __enter__(self) -> _StopWatch:
        return self.start()

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _watch(self) -> None:
        """Read the run's row until it ends, then stop the signal and leave.

        Three things end this thread: the run reaching a terminal state, the signal being stopped by whoever owns it,
        and the row going away - a run that no longer exists will never reach a terminal state, so watching it is work
        with no possible answer. A read that fails is not a stop, but it backs off: the thread keeps watching at up to
        ``STOP_CHECK_MAX_SECONDS`` and says so at most once a minute, because a database that went away is the normal
        end of a test that left a run unfinished and it must not cost a traceback a second for the life of the process.

        The wait between reads is the signal's own event, not a sleep, so a stop ends the thread at once instead of up
        to one interval late.
        """
        delay = STOP_CHECK_SECONDS
        next_complaint = 0.0
        while not self.signal.stopped:
            try:
                with self._engine.connect() as c:
                    state = runs.state(c, self._job.run_id)
            except NoResultFound:  # the run's row is gone: nothing to watch, and nothing will ever end it
                self.signal.stop()
                return
            except Exception:  # noqa: BLE001 - a read that cannot answer is not a stop
                now = time.monotonic()
                if now >= next_complaint:
                    next_complaint = now + STOP_CHECK_FAILURE_LOG_SECONDS
                    log.warning("the stop check failed during a run; treating it as not stopped", exc_info=True)
                delay = min(delay * 2, STOP_CHECK_MAX_SECONDS)
            else:
                delay = STOP_CHECK_SECONDS
                next_complaint = 0.0
                if state in runs.TERMINAL:  # the run ended: cancelled, failed or finished, either way this is done
                    self.signal.stop()
                    return
            self.signal.wait_stopped(delay)


def _stop_watch(signal: StopSignal | None, engine: Engine, job: leases.ClaimedJob) -> _StopWatch:
    """The run's stop signal and the thread that fills it, for a caller that supplied none.

    The caller starts it and closes it; see :class:`_StopWatch` for why the closing is not optional.
    """
    return _StopWatch(signal, engine, job)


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

def _budget_ceiling(limits: Limits) -> tuple[int, int]:
    """The review's ceilings: the model budget the shares were always cut from, plus the policy review's allowance.

    The allowance is added once, not scaled by how many declarations the scope holds, so a review with one declaration
    and a review with eight have the same ceiling. It is a separate pot rather than a bigger one: the specialists'
    shares and the reviewer's third are still cut from ``SpecialistSeam.totals(limits)``, which reads
    ``model_calls_per_review`` and ``total_tokens_per_review`` and does not move, and a policy review task is clamped to
    the allowance. So what the policy review spends can never come out of the twelve calls and twenty-four thousand
    tokens the other agents were planned against, and what they spend cannot come out of its allowance.

    Read from the limits and never restated here: the four values are ``policy_review_calls_per_review``,
    ``policy_review_tokens_per_review``, ``model_calls_per_review`` and ``total_tokens_per_review`` (ADR-016).
    """
    return (limits.model_calls_per_review + limits.policy_review_calls_per_review,
            limits.total_tokens_per_review + limits.policy_review_tokens_per_review)


def _restored_budget(engine: Engine, job: leases.ClaimedJob, limits: Limits, side: AgentSide | None = None) -> ReviewBudget:
    """The review's one budget, seeded from what earlier attempts of the run durably spent (H1, M9).

    The budget itself lives in ``review_budgets`` and ``model_requests``, so the ceilings and the
    duplicate guard hold across processes and not only inside this one; see
    :class:`tracex.agents.models.budget.SharedReviewBudget`.

    Built from the limits and nothing a caller supplies: the review's model budget plus the policy review's allowance
    (:func:`_budget_ceiling`), so the two pots are one ceiling here and two shares above.
    The shared account includes every reservation, even when a worker died before writing usage for a
    retry or a repair. For runs without a dispatch ledger, recover from usage and the agent's higher
    recorded spend, presuming one call for an unfinished agent with no usage row.
    """
    side = side or agent_side()
    calls_ceiling, tokens_ceiling = _budget_ceiling(limits)
    budget = side.budget_for(engine, job, calls_ceiling, tokens_ceiling)
    ledger = budget.resume_dispatches()
    with engine.begin() as c:
        tot = c.execute(
            text("SELECT count(*), COALESCE(sum(charged_tokens),0), COALESCE(sum(cost),0), count(cost) "
                 "FROM model_usage WHERE project_id=:p AND run_id=:r"), {"p": job.project_id, "r": job.run_id}).one()
        rows = c.execute(
            text("SELECT ar.state, ar.budget, ar.usage, count(m.id) AS n, COALESCE(sum(m.charged_tokens),0) AS tok "
                 "FROM agent_runs ar LEFT JOIN model_usage m ON m.agent_run_id=ar.id "
                 "WHERE ar.project_id=:p AND ar.run_id=:r GROUP BY ar.id"), {"p": job.project_id, "r": job.run_id}).all()
    calls, tokens, stopped = int(tot[0]), int(tot[1]), False
    presumed: list[int] = []
    for r in rows:
        usage, plan = dict(r.usage or {}), dict(r.budget or {})
        stopped = stopped or bool(usage.get("budget_stopped"))
        calls += max(0, int(usage.get("attempt_calls", usage.get("model_calls", 0)) or 0) - int(r.n))
        tokens += max(0, int(usage.get("attempt_tokens", usage.get("charged_tokens", 0)) or 0) - int(r.tok))
        if r.state in ("queued", "running") and int(r.n) == 0:
            # An agent that never finished may have made a call the durable rows do not carry.
            if ledger:
                presumed.append(int(plan.get("restore_tokens", 0)))
            else:
                calls += 1
                tokens += int(plan.get("restore_tokens", 0))
    if ledger:
        # The ledger is the account: it holds every call this review dispatched, charged where it was charged, so
        # it is kept rather than replaced - a call that went out before a crash may have been billed and its charge
        # stays. What the ledger cannot hold is a worker that died before it registered the call at all. It says so
        # itself: a dispatch it holds with no usage row is one it has already charged, so those calls are taken off
        # the presumption, and what is left is the calls it never saw.
        missed = budget.unreserved_dispatches()
        unseen = presumed[missed:]
        budget.presume(len(unseen), sum(unseen))
        return budget
    if calls or tokens or stopped:
        budget.restore(calls, tokens, Decimal(str(tot[2])) if tot[3] else None, int(tot[3]), stopped=stopped)
    return budget

def _publish(engine: Engine, job: leases.ClaimedJob, pub: Publication) -> str:
    """Publish through the stage module, handed the two writes only the driver makes: the stage rows and the run row."""
    return publish.publish(engine, job, pub, move_stage=_stage, set_run=_set_run)
