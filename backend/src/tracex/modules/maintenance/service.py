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
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Engine, text

from tracex.core.limits import Limits
from tracex.infrastructure.storage.objects import ObjectStore
from tracex.modules.projects.purge import purge_due_projects
from tracex.modules.reviews.tool_cache import sweep_expired

log = logging.getLogger("tracex.maintenance")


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


def _referenced(conn: Any, project_id: Any, key: str) -> bool:
    """True when an artifact version in the project still names this stored object."""
    return (
        conn.execute(
            text("SELECT 1 FROM artifact_versions WHERE project_id = :p AND object_key = :k LIMIT 1"),
            {"p": project_id, "k": key},
        ).first()
        is not None
    )


def expire_upload_intents(
    engine: Engine, store: ObjectStore, now: datetime, *, limit: int = 200
) -> tuple[int, int]:
    """Mark abandoned intents ``expired`` and delete the bytes nothing else references.

    An intent is abandoned when it is still ``pending`` past its ``expires_at``: an intent was issued, the bytes may
    have been uploaded, and no finalize followed. The row stays, because it is the record of what was attempted and
    the project purge is what removes it; the bytes go.

    Two sets of bytes are deliberately kept. The bytes an intent reuses rather than owns (``reuse_object_key``,
    ADR-028) belong to another artifact. And any key an ``artifact_versions`` row in the project names, because
    identical bytes are stored once per project and reused, so deleting them would break an artifact that is still
    readable.
    """
    expired = 0
    objects = 0
    with engine.begin() as conn:
        rows = conn.execute(
            text(
                "SELECT id, project_id, object_key, reuse_object_key FROM upload_intents "
                "WHERE state = 'pending' AND expires_at <= :now "
                "ORDER BY expires_at LIMIT :limit FOR UPDATE SKIP LOCKED"
            ),
            {"now": now, "limit": limit},
        ).all()
        for row in rows:
            key = str(row.object_key).split("@", 1)[0]
            if row.reuse_object_key is None and not _referenced(conn, row.project_id, key):
                objects += store.delete_all_versions(key)
            conn.execute(
                text("UPDATE upload_intents SET state = 'expired', updated_at = :now WHERE id = :i AND state = 'pending'"),
                {"now": now, "i": row.id},
            )
            expired += 1
    if expired:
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
    """One maintenance pass: purge, then the two sweeps. Safe to run again immediately."""
    purged = purge_due_projects(engine, store, limits, now, limit=project_limit)
    expired, intent_objects = expire_upload_intents(engine, store, now, limit=intent_limit)
    keys = expire_idempotency_records(engine, limits, now, limit=key_limit)
    cached = sweep_expired(engine, store, now)
    report = MaintenanceReport(
        projects=len(purged),
        rows=sum(item.rows_removed for item in purged),
        objects=sum(item.objects_removed for item in purged),
        intents_expired=expired,
        intent_objects=intent_objects,
        idempotency_records=keys,
        cache_entries=cached,
    )
    log.info(
        "maintenance pass finished: %d projects (%d rows, %d object versions), %d intents expired (%d object versions), "
        "%d idempotency records, %d expired cache entries",
        report.projects,
        report.rows,
        report.objects,
        report.intents_expired,
        report.intent_objects,
        report.idempotency_records,
        report.cache_entries,
    )
    return report
