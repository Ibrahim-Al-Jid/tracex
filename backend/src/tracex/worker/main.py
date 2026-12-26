"""Worker entrypoint: claim one job at a time, run the pipeline, repeat. ``python -m tracex.worker.main``."""

from __future__ import annotations

import logging
import os
import signal
import socket
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Engine

from tracex.agents.models import wiring
from tracex.agents.models.gateway import ModelGateway
from tracex.bootstrap import model_seam
from tracex.bootstrap.agent_side import build_agent_side
from tracex.bootstrap.storage import build_store
from tracex.core.limits import Limits, load_limits
from tracex.core.settings import Settings, get_settings
from tracex.core.stop import StopSignal
from tracex.deterministic.catalog import load_registry
from tracex.engine.run import Attempt, abandon, is_cancelled, process_job
from tracex.infrastructure.database.session import make_engine
from tracex.infrastructure.jobs import leases
from tracex.infrastructure.observability import metrics
from tracex.infrastructure.observability.logging import configure_logging, install_safe_excepthooks, request_id_var
from tracex.infrastructure.storage.objects import ObjectStore
from tracex.seam import SpecialistSeam

log = logging.getLogger("tracex.worker")

# Asked for by SIGTERM. A worker that has one is on its way out: it claims nothing new, and the job in its hands is
# allowed to finish, because its lease is what hands that job to another worker if this process does not get there.
_shutdown = threading.Event()


def request_shutdown(signum: int, _frame: object) -> None:
    """SIGTERM: stop claiming, finish the run in hand, and leave the lease to decide the rest."""
    log.info("shutdown requested", extra={"fields": {"signal": signum}})
    _shutdown.set()


class SeamFactory:
    """The per-run seam the pipeline dispatches model work with (D3/D4/D5).

    One factory per worker process, one seam per claimed job: the connection is the run's own, pinned when the scan
    was created, so it can only be resolved once the job exists. A run that pinned none gets ``None`` and the pipeline
    keeps its deterministic-only behaviour with ``model_not_configured``.
    """

    def __init__(self, engine: Engine, gateway: ModelGateway) -> None:
        self.engine = engine
        self.gateway = gateway

    def __call__(self, job: leases.ClaimedJob) -> SpecialistSeam | None:
        return model_seam.seam_for_run(self.engine, self.gateway, job.project_id, job.run_id)


def keep_the_lease(engine: Engine, job: leases.ClaimedJob, limits: Limits, now: Callable[[], datetime],
                   stop: threading.Event, interval: float, on_lost: Callable[[], None] | None = None,
                   on_cancelled: Callable[[], None] | None = None) -> None:
    """Renew the claim every ``interval`` seconds until ``stop`` is set. A lost lease ends this; anything else retries.

    Returning on any exception used to end the renewal for the rest of the run, so one transient database error lapsed
    the lease, another worker legitimately reclaimed the job and ran it again, and this worker kept working on it too.

    ``on_lost`` is called when the claim is gone. The run itself is not this thread's to end: the writes of an attempt
    that lost its claim are refused by the fence anyway, so all that is left to stop is the work. What the attempt
    leaves behind is what it had already committed, which is what the next owner finds.

    ``on_cancelled`` is called when the run's own row says cancelled, read on this thread's existing transaction. This
    thread is the process's one timed reader of the database, so the cancel is found here rather than by the work: a
    stage then waits on the signal instead of querying once a second from inside a model call.
    """
    while not stop.wait(interval):
        try:
            with engine.begin() as c:
                leases.heartbeat(c, job, now(), limits.lease_seconds)
                if on_cancelled is not None and is_cancelled(c, job):
                    on_cancelled()
        except leases.StaleLease:
            log.warning("heartbeat lost for job %s: the claim is no longer ours", job.job_id)
            if on_lost is not None:
                on_lost()
            return
        except Exception:  # noqa: BLE001 - one bad answer from the database is not a lost lease
            log.warning("heartbeat failed for job %s; retrying in %.0fs", job.job_id, interval, exc_info=True)


def run_once(engine: Engine, settings: Settings, limits: Limits, store: ObjectStore, worker_id: str,
             now: Callable[[], datetime] = lambda: datetime.now(UTC),
             specialists: SpecialistSeam | None = None,
             seam_for: Callable[[leases.ClaimedJob], SpecialistSeam | None] | None = None) -> str | None:
    """Process at most one job. Returns the final run state, or None when the queue is empty.

    A job that has used every attempt it is allowed is closed here, in the claim's transaction, and answers None too:
    it produced no run state because nothing ran it. ``seam_for`` is the production seam (``SeamFactory``): the
    pipeline calls it once per job with the job it claimed, because the connection belongs to the run.
    """
    if settings.analyzer_tool_root is None:
        raise RuntimeError("TRACEX_ANALYZER_TOOL_ROOT is required to run the worker")
    claimed_at = now()
    with engine.begin() as conn:
        claimed = leases.claim_next(conn, worker_id, claimed_at, limits.lease_seconds)
        if isinstance(claimed, leases.Exhausted):
            abandon(conn, claimed, now())
            return None
    job = claimed
    if job is None:
        return None
    # A job that waited in the queue is a queue that is falling behind, and nothing else reports it. The threshold is
    # an alert, not a refusal: the job still runs, and the line carries the age so the size of the backlog is visible.
    waited = (claimed_at - job.queued_at).total_seconds()
    # One id for everything this job writes to the log and the audit trail, so a report can be followed from the
    # job's first log line to its last (the API's request id is a different, per-request id).
    request_id_var.set(f"job-{job.job_id}")
    # The one line that joins the two ids: the API request that asked for this scan and the job that runs it.
    log.info("job claimed", extra={"fields": {"origin_request_id": job.origin_request_id, "attempt": job.attempt}})
    metrics.observe("job_queue_age_seconds", waited)
    if waited > limits.queue_age_alert_seconds:
        log.warning("job %s waited %.0fs in the queue, past the %ds alert threshold",
                    job.job_id, waited, limits.queue_age_alert_seconds)
    # The lease is short on purpose (a crashed worker must not hold a job). A long run therefore has to keep
    # renewing it, or another worker legitimately reclaims the job and runs it twice.
    stop = threading.Event()
    lost = threading.Event()
    interval = leases.renewal_interval(limits.lease_seconds, limits.heartbeat_stale_seconds)

    cancel = StopSignal()

    def beat() -> None:
        keep_the_lease(engine, job, limits, now, stop, interval, on_lost=lost.set, on_cancelled=cancel.stop)

    beat_thread = threading.Thread(target=beat, name="lease-heartbeat", daemon=True)
    beat_thread.start()
    started = time.monotonic()
    outcome = "error"
    try:
        result = process_job(Attempt(
                                          engine=engine,
                                          job=job,
                                          store=store,
                                          reg=load_registry(),
                                          limits=limits,
                                          tool_root=Path(settings.analyzer_tool_root),
                                          now=now(),
                                          specialists=specialists,
                                          side=build_agent_side(),
                                          clock=now,
                                          seam_for=seam_for,
                                          parallelism=settings.analyzer_parallelism,
                                          tool_cache=settings.tool_cache_enabled,
                                          should_stop=lost.is_set,
                                          stop=cancel,
                                      ))
        outcome = "done"
        return result
    except leases.StaleLease as stale:
        # The loop that catches this has no job in scope, and the per-job log context is cleared in the finally below,
        # so the id it needs to name the run is attached here, while the attempt still knows it.
        # Bound under its own name and not `lost`: `lost` is the Event the heartbeat sets, and the handler only worked
        # because the `finally` below never read it. The next edit that reported on the lost claim from there would have
        # got a NameError on the exception path, which is the hardest one to exercise (IMP-55).
        stale.job_id = job.job_id if stale.job_id is None else stale.job_id
        raise
    finally:
        metrics.observe("job_duration_seconds", time.monotonic() - started, outcome=outcome)
        request_id_var.set("-")
        stop.set()
        beat_thread.join(timeout=5.0)
        if beat_thread.is_alive():
            # The thread is a daemon and stops renewing as soon as it returns from the call it is in, so this is a
            # slow database call, not a lease that outlives the run. Said out loud because it is the one way a
            # heartbeat can outlive the attempt that started it.
            log.warning("the heartbeat for job %s did not stop within 5s", job.job_id)


def worker_identity() -> str:
    """Who holds a claim, as ``jobs.leased_by`` records it.

    The host name alone named a host, not a worker: two worker processes on one host wrote the same value, so the row
    could not say which of them was working. Nothing decides anything by this value (the claim is the lease generation),
    so adding the process id changes no behaviour and only makes the record mean what it says.
    """
    return f"{socket.gethostname()}:{os.getpid()}"


def serve(engine: Engine, settings: Settings, limits: Limits, store: ObjectStore, worker_id: str,
          seam_for: Callable[[leases.ClaimedJob], SpecialistSeam | None] | None = None,
          once: Callable[..., str | None] | None = None) -> None:
    """Claim and run jobs until a shutdown is asked for.

    The idle wait is the shutdown event's own, so an idle worker stops the moment it is asked to instead of after the
    current sleep. A stop that arrives during a run takes effect at the next claim, which is what the plan's graceful
    SIGTERM asks for: the heartbeat is stopped and joined by ``run_once``'s ``finally``, and the lease covers a process
    that does not reach its next claim.
    """
    # Resolved here, not as a default argument: the entrypoint has to stay replaceable, and a default would freeze the
    # function this module held when it was imported.
    once = run_once if once is None else once
    while not _shutdown.is_set():
        try:
            if once(engine, settings, limits, store, worker_id, seam_for=seam_for) is None:
                _shutdown.wait(2.0)
        except leases.StaleLease as lost:
            # A claim that lapsed before the attempt used it is a race this worker lost, not a fault: another worker
            # owns the job now and nothing here is broken. It was logged at ERROR with a traceback and then waited five
            # seconds, which read as a failure in the log and idled a worker that had nothing to back off from.
            log.info("job %s lost its claim before this attempt used it", lost.job_id,
                     extra={"fields": {"job_id": None if lost.job_id is None else str(lost.job_id)}})
        except Exception:  # noqa: BLE001 - one bad iteration must not stop the worker
            log.error("worker iteration failed", exc_info=True)
            _shutdown.wait(5.0)
    log.info("worker stopped", extra={"fields": {"worker_id": worker_id}})


def require_configuration(settings: Settings) -> None:
    """Refuse to start on a setting the pipeline cannot run without, and name it.

    A worker missing its analyzer root used to start, claim a job, raise inside the claim's transaction and be caught
    by the loop's own handler, so it logged a failure every few seconds and rotated the same job's lease forever: the
    container looked healthy while nothing could ever run. A setting that is missing is not a transient fault, so it is
    answered once, before the loop, and the process exits non-zero with the name of the setting it needs.
    """
    missing: list[str] = []
    if settings.analyzer_tool_root is None:
        missing.append("TRACEX_ANALYZER_TOOL_ROOT")
    if missing:
        raise SystemExit(f"worker cannot start: set {', '.join(missing)} to the directory the analyzer binaries live "
                         f"in. A worker without it would claim jobs it cannot run.")


def main() -> None:
    install_safe_excepthooks()  # a crash before logging is configured must not print an unscrubbed traceback
    settings = get_settings()
    configure_logging(settings.log_level)
    require_configuration(settings)  # a misconfigured worker exits here, before it can claim anything
    engine = make_engine(
        settings.database_url,
        statement_timeout_ms=settings.statement_timeout_ms,
        idle_in_transaction_timeout_ms=settings.idle_in_transaction_timeout_ms,
    )
    store = build_store(settings)
    limits, worker_id = load_limits(), worker_identity()
    # The model layer is wired here, once: every scan this worker runs dispatches through its own pinned connection.
    seam_for = SeamFactory(engine, wiring.build_gateway(engine, settings, limits))
    signal.signal(signal.SIGTERM, request_shutdown)
    serve(engine, settings, limits, store, worker_id, seam_for=seam_for)


if __name__ == "__main__":
    main()
