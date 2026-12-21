"""The periodic pass that finishes what the request path leaves behind (ADR-034).

Nothing here is on a request path. Each of the three jobs is idempotent and takes a bounded batch, so a pass can be
run as often as the deployment likes and a slow pass cannot grow without limit:

1. Projects whose restore window has closed are purged, by `modules.projects.purge`, exactly as the operator-run
   entrypoint does it.
2. Upload intents that were given an intent, and possibly bytes, and were never finalized are marked ``expired``,
   and their bytes are deleted unless something else in the project still references them.
3. Idempotency-Key records older than ``idempotency_record_ttl_seconds`` are deleted.

The object store is reached while a transaction is open, which is acceptable here and not in a request: a pass is
one process doing one bounded batch, and the alternative (delete bytes outside the transaction) can lose track of
bytes it wrote if the process dies in between.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Engine, text

from tracex.core.limits import Limits
from tracex.deterministic.dispatch.cache import sweep_expired
from tracex.infrastructure.storage.objects import ObjectStore, ObjectStoreError
from tracex.modules.ingestion.service import stored_ref
from tracex.modules.projects.purge import purge_due_projects

log = logging.getLogger("tracex.maintenance")

#: The partitioned tables and the column each is partitioned on.
PARTITIONED: dict[str, str] = {"audit_events": "occurred_at"}

#: Months kept open ahead of now, so an insert never lands outside a partition.
PARTITION_MONTHS_AHEAD = 2

#: The smallest audit window the pass will honour. A value below this drops no partition: the number comes from
#: configuration, and a typo or a bad override must not be able to delete the trail it exists to keep.
AUDIT_RETENTION_FLOOR_DAYS = 30

_PARTITION_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


@dataclass(frozen=True)
class MaintenanceReport:
    """What one pass did, in rows. A quiet pass is all zeros."""

    projects: int = 0
    rows: int = 0
    objects: int = 0
    intents_expired: int = 0
    intent_objects: int = 0
    idempotency_records: int = 0
    cache_entries: int = 0
    raw_diagnostics: int = 0
    sessions: int = 0
    reset_tokens: int = 0
    exports: int = 0
    verifications: int = 0
    audit_partitions: int = 0
    partitions_created: int = 0


def _referenced(conn: Any, project_id: Any, key: str) -> bool:
    """True when something in the project still names this stored object.

    An artifact version is the ordinary case: identical bytes are stored once per project and reused (ADR-028). An
    intent that reuses another intent's bytes names the same key without owning it, so it is checked too: deleting
    the bytes a later finalize is about to read would close that upload as ``object_missing``.
    """
    return (
        conn.execute(
            text(
                "SELECT 1 FROM artifact_versions WHERE project_id = :p AND object_key = :k "
                "UNION ALL SELECT 1 FROM upload_intents WHERE project_id = :p AND reuse_object_key = :k LIMIT 1"
            ),
            {"p": project_id, "k": key},
        ).first()
        is not None
    )


def expire_upload_intents(
    engine: Engine, store: ObjectStore, now: datetime, *, limit: int = 200
) -> tuple[int, int]:
    """Mark abandoned intents ``expired``, then reclaim the bytes no intent can still need.

    An intent is abandoned when it is still ``pending`` past its ``expires_at``: an intent was issued, the bytes may
    have been uploaded, and no finalize followed. The row stays, because it is the record of what was attempted and
    the project purge is what removes it; the bytes go.

    A ``rejected`` intent's bytes go the same way. ``ingestion.service.reject`` marks the intent and nothing else: the
    rejection is committed by the request that made it (``CommitOnError``), and a deletion cannot be part of that
    transaction because it cannot be rolled back. Without this sweep the bytes of every rejected archive, which is
    exactly the path hostile input takes, stayed in the store for the life of the project with no row that would ever
    delete them (ERR-25). The state stays ``rejected`` here: it is what tells the person why their upload closed.

    Three steps, because only one of them is a transaction (ERR-05, IMP-05):

    1. One transaction selects the intents that are due and marks them ``expired``. It commits before any byte moves,
       so a failure afterwards cannot roll back a state whose bytes are already gone.
    2. The bytes are deleted outside any transaction, for every intent that still names a stored version: the ones
       just marked, and any a previous pass marked but could not finish, because the row keeps the version it points
       at until its bytes are actually gone.
    3. A second transaction clears that version pointer on the rows whose bytes are gone. That is what makes the
       work recoverable: a crash between 2 and 3 leaves the pointer, so the next pass finds the row again, while a
       finished row is not looked at twice. The key itself stays as the record of what was uploaded.

    Two sets of bytes are deliberately kept, and keep their pointer: the bytes an intent reuses rather than owns
    (``reuse_object_key``, ADR-028) belong to another artifact, and any key an artifact version or another intent in
    the project names, because identical bytes are stored once per project and reused, so deleting them would break
    something that is still readable.
    """
    expired = 0
    with engine.begin() as conn:
        due = conn.execute(
            text(
                "SELECT id FROM upload_intents WHERE state = 'pending' AND expires_at <= :now "
                "ORDER BY expires_at LIMIT :limit FOR UPDATE SKIP LOCKED"
            ),
            {"now": now, "limit": limit},
        ).all()
        if due:
            conn.execute(
                text("UPDATE upload_intents SET state = 'expired', updated_at = :now WHERE id = ANY(:ids)"),
                {"now": now, "ids": [row.id for row in due]},
            )
            expired = len(due)

    # What still owes a deletion: every expired or rejected intent that still names a version, in either shape the
    # table can be in. The rows this code writes carry the version in the column; a row written before 0045 carries it
    # packed into the key. Both are read here, so a row left in either shape still has its bytes reclaimed (IMP-52).
    with engine.begin() as conn:
        owing = conn.execute(
            text(
                "SELECT id, project_id, object_key, object_version, reuse_object_key FROM upload_intents "
                "WHERE state IN ('expired', 'rejected') "
                "AND (object_version IS NOT NULL OR object_key LIKE '%@%') "
                "ORDER BY updated_at LIMIT :limit FOR UPDATE SKIP LOCKED"
            ),
            {"limit": limit},
        ).all()
        owed = []
        for row in owing:
            ref = stored_ref(str(row.object_key), row.object_version)
            if row.reuse_object_key is None and not _referenced(conn, row.project_id, ref.key):
                owed.append((row.id, ref.key))

    objects = 0
    finished: list[Any] = []
    for intent_id, key in owed:
        try:
            objects += store.delete_all_versions(key)
        except ObjectStoreError:
            # The store could not answer now. The pointer stays, so the next pass tries this one again rather than
            # forgetting it, and nothing about the state is wrong in the meantime.
            log.warning("upload bytes could not be removed; the next pass retries", extra={"fields": {"key": key}})
            continue
        finished.append(intent_id)
    if finished:
        with engine.begin() as conn:
            conn.execute(
                # Both shapes end up as the one this code writes: a plain key with no version, because the bytes the
                # version named are gone. The key is unpacked as well, so a row written before 0045 is not left
                # claiming a version in its key (IMP-52).
                text("UPDATE upload_intents SET object_key = split_part(object_key, '@', 1), object_version = NULL, "
                     "updated_at = :now WHERE id = ANY(:ids)"),
                {"now": now, "ids": finished},
            )
    if expired or objects:
        log.info("expired %d abandoned upload intents, removed %d object versions", expired, objects)
    return expired, objects


def expire_idempotency_records(engine: Engine, limits: Limits, now: datetime, *, limit: int = 1000) -> int:
    """Delete Idempotency-Key records past their retention.

    A key exists so a retry replays the first answer, which is a matter of seconds or minutes. The window is
    ``idempotency_record_ttl_seconds`` (7 days; ADR-034, and the owner can change it). Deleting a record only means a
    replay after the window is treated as a new request; it never changes an answer already given.
    """
    cutoff = now - timedelta(seconds=limits.idempotency_record_ttl_seconds)
    with engine.begin() as conn:
        removed = conn.execute(
            text(
                "WITH due AS (SELECT id FROM idempotency_records WHERE created_at < :cutoff "
                "ORDER BY created_at LIMIT :limit) "
                "DELETE FROM idempotency_records WHERE id IN (SELECT id FROM due)"
            ),
            {"cutoff": cutoff, "limit": limit},
        ).rowcount
    return int(removed or 0)


def _month_start(moment: datetime, offset: int = 0) -> datetime:
    """The first instant of the month ``offset`` months from ``moment``, in UTC."""
    total = moment.year * 12 + (moment.month - 1) + offset
    return moment.replace(year=total // 12, month=total % 12 + 1, day=1, hour=0, minute=0, second=0,
                          microsecond=0, tzinfo=moment.tzinfo or UTC)


def ensure_partitions(engine: Engine, now: datetime, *, months_ahead: int = PARTITION_MONTHS_AHEAD) -> int:
    """Create the month partitions from this month to ``months_ahead`` that do not exist yet. Returns how many.

    Audit events are partitioned by month (migration 0023), so an insert for a month with no partition fails.
    ``security_events`` was partitioned the same way and the table was dropped (migration 0035), so the table this
    covers is the one that is still there. This is the step that keeps that from happening: every pass makes sure the
    current month and the two after it exist, and a pass runs every 15 minutes (ADR-034), so a deployment is never a
    month late.
    """
    created = 0
    with engine.begin() as conn:
        for table, _key in PARTITIONED.items():
            for offset in range(months_ahead + 1):
                start, end = _month_start(now, offset), _month_start(now, offset + 1)
                name = f"{table}_{start:%Y_%m}"
                if conn.execute(text("SELECT to_regclass(:n)"), {"n": name}).scalar() is not None:
                    continue
                # DDL takes no bound parameters in the partition bound, and both values are ours: a generated name
                # and two ISO timestamps from _month_start.
                conn.execute(text(f"CREATE TABLE {name} PARTITION OF {table} "
                                  f"FOR VALUES FROM ('{start.isoformat()}') TO ('{end.isoformat()}')"))
                created += 1
    return created


def drop_expired_partitions(engine: Engine, limits: Limits, now: datetime, *, table: str) -> int:
    """Drop the partitions of one table whose whole range ends before the retention window. Returns how many.

    A partition is dropped whole, which is a schema operation: no row is ever deleted, so the immutability trigger
    (ADR-027) is untouched and an in-window row still cannot be deleted by anything. A window below
    ``AUDIT_RETENTION_FLOOR_DAYS`` drops nothing and logs why.
    """
    if limits.audit_retention_days < AUDIT_RETENTION_FLOOR_DAYS:
        log.error("audit retention %s days is below the %s day floor; dropping no partition",
                  limits.audit_retention_days, AUDIT_RETENTION_FLOOR_DAYS)
        return 0
    cutoff = now - timedelta(days=limits.audit_retention_days)
    dropped = 0
    with engine.begin() as conn:
        bounds = conn.execute(
            text("SELECT c.relname AS name, pg_get_expr(c.relpartbound, c.oid) AS bound "
                 "FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid "
                 "JOIN pg_class p ON p.oid = i.inhparent WHERE p.relname = :t"),
            {"t": table}).all()
        for name, bound in bounds:
            found = re.search(r"TO \('([^']+)'\)", bound or "")
            if found is None or not _PARTITION_NAME.fullmatch(name):
                continue  # a DEFAULT partition has no upper bound, and is never dropped
            upper = datetime.fromisoformat(found.group(1))
            if upper.tzinfo is None:
                upper = upper.replace(tzinfo=UTC)
            if upper <= cutoff:
                conn.execute(text(f"DROP TABLE {name}"))
                dropped += 1
    return dropped


def expire_audit_events(engine: Engine, limits: Limits, now: datetime) -> int:
    """Retention for audit events: drop the month partitions wholly outside the window.

    The name is the history: this used to expire ``security_events`` too, and that table no longer exists (migration
    0035). It keeps its name because the retention value, the maintenance pass and the operation's own runbook name it.
    """
    return sum(drop_expired_partitions(engine, limits, now, table=table) for table in PARTITIONED)


def expire_raw_diagnostics(engine: Engine, store: ObjectStore, limits: Limits, now: datetime,
                           limit: int = 200) -> int:
    """Drop the tool output kept for diagnostics once its retention window has passed.

    The output is what a disputed finding is answered with, so it is worth keeping; it is also the largest thing a
    review leaves behind, and ``raw_diagnostic_ttl_seconds`` is the limit that says for how long. The row keeps its
    place and loses its reference, so a reader can tell "expired" from "never kept".

    The reference is cleared and committed before any object is deleted (IMP-35). The sweep used to hold row locks
    across up to 200 deletions inside one transaction, which the module's own docstring says a request must not do and
    which the pass had the same reason to avoid: the store is a different system, and a deletion cannot be rolled back
    with the transaction that names it. A crash after the commit leaves an object nothing points at, which the project
    purge removes; a crash before it leaves the rows exactly as they were.
    """
    cutoff = now - timedelta(seconds=limits.raw_diagnostic_ttl_seconds)
    keys: list[str] = []
    with engine.begin() as c:
        rows = c.execute(
            text("SELECT id, project_id, raw_output_ref FROM tool_runs WHERE raw_output_ref IS NOT NULL "
                 "AND created_at < :cutoff ORDER BY created_at LIMIT :limit FOR UPDATE SKIP LOCKED"),
            {"cutoff": cutoff, "limit": limit}).all()
        for row in rows:
            keys.append(str(row.raw_output_ref).split("@", 1)[0])
            c.execute(text("UPDATE tool_runs SET raw_output_ref=NULL WHERE id=:id AND project_id=:p"),
                      {"id": row.id, "p": row.project_id})
    for key in keys:
        try:
            store.delete_all_versions(key)
        except ObjectStoreError:
            # The row no longer points at it, so nothing reads it; the project purge removes what is left, and the
            # line names the object so an operator can find it (ERR-43).
            log.warning("raw diagnostic object could not be removed", extra={"fields": {"key": key}})
    return len(keys)


def sweep_finished_rows(engine: Engine, store: ObjectStore, limits: Limits, now: datetime, *,
                        limit: int = 1000) -> tuple[int, int, int, int]:
    """Delete the rows four other features leave behind: dead sessions, spent reset tokens, old exports and old
    verification history.

    All four grow with use and nothing removed them: the pass swept projects, intents, idempotency records, the tool
    cache, raw diagnostics, partitions and audit events, and a search of this module for a delete against any of these
    returned nothing (IMP-45). Each delete is bounded by ``limit`` and takes the oldest rows first, so one pass cannot
    run long and a backlog drains over several passes.

    An export row is removed with the object it names: the reference is deleted in the transaction and the bytes go
    after the commit, which is the order every other deletion here follows. A session is removed only once it is past
    its expiry by ``dead_session_grace_seconds``, so a support question about a sign-out still has the row to answer
    it. Verification history keeps the newest ``verification_history_per_connection`` rows per connection, which is what
    the audit trail is read for; older ones are the same answer repeated.
    """
    cutoff = now - timedelta(seconds=limits.dead_session_grace_seconds)
    export_cutoff = now - timedelta(days=limits.export_retention_days)
    export_keys: list[str] = []
    with engine.begin() as conn:
        sessions = conn.execute(
            text("WITH due AS (SELECT id FROM sessions WHERE expires_at < :cutoff ORDER BY expires_at LIMIT :limit) "
                 "DELETE FROM sessions WHERE id IN (SELECT id FROM due)"),
            {"cutoff": cutoff, "limit": limit}).rowcount or 0
        resets = conn.execute(
            text("WITH due AS (SELECT id FROM password_reset_tokens "
                 "WHERE expires_at < :cutoff OR (used_at IS NOT NULL AND used_at < :cutoff) "
                 "ORDER BY expires_at LIMIT :limit) "
                 "DELETE FROM password_reset_tokens WHERE id IN (SELECT id FROM due)"),
            {"cutoff": cutoff, "limit": limit}).rowcount or 0
        exports = conn.execute(
            text("WITH due AS (SELECT id, object_ref FROM exports WHERE created_at < :cutoff "
                 "ORDER BY created_at LIMIT :limit) "
                 "DELETE FROM exports WHERE id IN (SELECT id FROM due) RETURNING object_ref"),
            {"cutoff": export_cutoff, "limit": limit}).all()
        export_keys = [str(row.object_ref).split("@", 1)[0] for row in exports if row.object_ref]
        verifications = conn.execute(
            text("WITH ranked AS (SELECT id, row_number() OVER (PARTITION BY model_connection_id "
                 "ORDER BY verified_at DESC NULLS LAST, id DESC) AS position "
                 "FROM model_connection_verification_history) "
                 "DELETE FROM model_connection_verification_history WHERE id IN "
                 "(SELECT id FROM ranked WHERE position > :keep)"),
            {"keep": limits.verification_history_per_connection}).rowcount or 0
    for key in export_keys:
        try:
            store.delete_all_versions(key)
        except ObjectStoreError:
            log.warning("export object could not be removed", extra={"fields": {"key": key}})
    return int(sessions), int(resets), len(export_keys), int(verifications)


def run_pass(
    engine: Engine,
    store: ObjectStore,
    limits: Limits,
    now: datetime,
    *,
    project_limit: int = 50,
    intent_limit: int = 200,
    key_limit: int = 1000,
) -> MaintenanceReport:
    """One maintenance pass: purge, the sweeps, then the partition window. Safe to run again immediately."""
    purged = purge_due_projects(engine, store, limits, now, limit=project_limit)
    expired, intent_objects = expire_upload_intents(engine, store, now, limit=intent_limit)
    keys = expire_idempotency_records(engine, limits, now, limit=key_limit)
    cached = sweep_expired(engine, store, now)
    diagnostics = expire_raw_diagnostics(engine, store, limits, now)
    sessions, resets, exports, verifications = sweep_finished_rows(engine, store, limits, now)
    created = ensure_partitions(engine, now)
    audit = expire_audit_events(engine, limits, now)
    report = MaintenanceReport(
        projects=len(purged),
        rows=sum(item.rows_removed for item in purged),
        objects=sum(item.objects_removed for item in purged),
        intents_expired=expired,
        intent_objects=intent_objects,
        idempotency_records=keys,
        cache_entries=cached,
        raw_diagnostics=diagnostics,
        sessions=sessions,
        reset_tokens=resets,
        exports=exports,
        verifications=verifications,
        audit_partitions=audit,
        partitions_created=created,
    )
    log.info(
        "maintenance pass finished: %d projects (%d rows, %d object versions), %d intents expired (%d object versions), "
        "%d idempotency records, %d expired cache entries, %d expired raw diagnostics",
        report.projects,
        report.rows,
        report.objects,
        report.intents_expired,
        report.intent_objects,
        report.idempotency_records,
        report.cache_entries,
        report.raw_diagnostics,
    )
    return report
