"""Purge a deleted project: stored objects first, then rows in dependency order, then an audit entry.

Blueprint 03: deletion revokes access immediately and purges object versions, caches and derived data;
there are no cascading deletes, so this module walks the tables in dependency order itself. Blueprint 06:
delete queues the purge and records completion.

Two phases, both idempotent, so a crash or a second worker cannot corrupt anything:

1. Objects. Every stored object under ``projects/{project_id}/`` is removed, plus any key the rows still
   name. Removal tolerates missing objects, so re-running is safe.
2. Rows. One transaction deletes every project-scoped row children-first, writes the ``project.purge``
   audit entry, and deletes the project row. Objects are gone before the rows that name them, so a crash
   in between leaves a project that is still ``deleting`` and whose rows point at missing bytes: nothing
   can read it (access was revoked at delete time) and the next run finishes the job.

Immutable tables (artifact_versions, evidence, reports, audit_events, ...) reject deletes unless the
transaction sets ``tracex.purge_project`` to the row's own project id (migration 0005, ADR-027). The
setting is transaction-local and this module is its only caller. Audit and security events are not
deleted: their project reference is cleared instead, so the record of what happened outlives the data.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import Connection, Engine, text

from tracex.core.limits import Limits
from tracex.infrastructure.storage.objects import ObjectStore, ObjectStoreError
from tracex.security import audit

log = logging.getLogger("tracex.purge")

PURGE_SETTING = "tracex.purge_project"

# Children before parents, derived from the foreign keys in infrastructure/database/schema.py.
# ``tests/test_project_purge.py`` fails if a project-scoped table is missing from this tuple.
# review_runs.manifest_id is cleared first in purge_project, so run_manifests can go before review_runs.
PROJECT_TABLES_IN_PURGE_ORDER: tuple[str, ...] = (
    # Idempotency-Key records name the project with ON DELETE RESTRICT, so they go before the project row;
    # a purged project takes its keyed replays with it.
    "idempotency_records",
    "indexed_files",
    "model_usage",
    "model_requests",
    "review_budgets",
    "resource_usage",
    "finding_rekey_0044",
    "finding_evidence",
    "risk_assessments",
    "finding_overrides",
    "finding_dispositions",
    "finding_occurrences",
    "findings",
    "candidate_evidence",
    "validation_decisions",
    "candidates",
    "evidence_links",
    "evidence",
    "observations",
    "coverage_records",
    "exports",
    "reports",
    "tool_runs",
    "agent_runs",
    "run_checkpoints",
    "stage_runs",
    "jobs",
    "scope_artifacts",
    "run_scopes",
    "run_manifests",
    "review_runs",
    "reviews",
    "source_snapshots",
    "upload_intents",
    # The two tables 0046 added name an artifact version (and an observation names an asset too), so they go before
    # both parents: a purge that reached artifact_versions first would be refused by the foreign key.
    "imported_observations",
    "artifact_links",
    "artifact_versions",
    "artifacts",
    "assets",
    "pending_object_deletions",
    "cache_entries",
)


@dataclass(frozen=True)
class PurgeReport:
    project_id: uuid.UUID
    object_keys: int
    objects_removed: int
    rows_removed: int


def due_project_ids(conn: Connection, now: datetime, grace_seconds: int, limit: int) -> list[uuid.UUID]:
    """Projects whose delete request is older than the grace period, oldest first."""
    rows = conn.execute(
        text(
            "SELECT id FROM projects WHERE state = 'deleting' AND updated_at <= :cutoff "
            "ORDER BY updated_at, id LIMIT :limit"
        ),
        {"cutoff": now - timedelta(seconds=grace_seconds), "limit": limit},
    ).all()
    return [row.id for row in rows]


def _object_keys(conn: Connection, project_id: uuid.UUID) -> list[str]:
    """Keys the rows name. The prefix listing in ``_delete_objects`` is what guarantees completeness."""
    rows = conn.execute(
        text(
            "SELECT object_key FROM artifact_versions WHERE project_id = :p "
            "UNION SELECT split_part(object_key, '@', 1) FROM upload_intents WHERE project_id = :p "
            "UNION SELECT object_ref FROM exports WHERE project_id = :p "
            "UNION SELECT output_ref FROM cache_entries WHERE project_id = :p"
        ),
        {"p": project_id},
    ).all()
    prefix = f"projects/{project_id}/"
    return sorted({row[0] for row in rows if row[0] and str(row[0]).startswith(prefix)})


def _delete_objects(store: ObjectStore, project_id: uuid.UUID, keys: list[str]) -> tuple[int, int]:
    """Remove every stored object of the project. Returns (keys touched, object versions removed)."""
    all_keys = sorted(set(keys) | set(store.list_keys(f"projects/{project_id}")))
    removed = 0
    touched = 0
    for key in all_keys:
        try:
            count = store.delete_all_versions(key)
        except ObjectStoreError:
            # A reference that is not an object key (for example an inline report reference). Not bytes.
            continue
        touched += 1
        removed += count
    return touched, removed


def purge_project(
    engine: Engine, store: ObjectStore, project_id: uuid.UUID, now: datetime, *, grace_seconds: int,
) -> PurgeReport | None:
    """Purge one project. Returns None when it is not a due, deleted project (already purged, or too recent)."""
    cutoff = now - timedelta(seconds=grace_seconds)
    with engine.begin() as conn:
        row = conn.execute(
            text("SELECT state, updated_at FROM projects WHERE id = :p FOR UPDATE"), {"p": project_id}
        ).first()
        if row is None or row.state != "deleting" or row.updated_at > cutoff:
            return None
        keys = _object_keys(conn, project_id)

    touched, removed = _delete_objects(store, project_id, keys)

    with engine.begin() as conn:
        row = conn.execute(
            text("SELECT state, updated_at FROM projects WHERE id = :p FOR UPDATE"), {"p": project_id}
        ).first()
        if row is None or row.state != "deleting":
            return None  # another worker finished first
        conn.execute(text("SELECT set_config(:name, :value, true)"), {"name": PURGE_SETTING, "value": str(project_id)})
        # review_runs.manifest_id names run_manifests with ON DELETE RESTRICT, which Postgres checks at once even
        # though the constraint is deferrable, so the pointer is cleared before run_manifests goes.
        conn.execute(text("UPDATE review_runs SET manifest_id = NULL WHERE project_id = :p"), {"p": project_id})
        rows_removed = 0
        for table in PROJECT_TABLES_IN_PURGE_ORDER:  # a fixed tuple of schema table names, never input
            statement = text(f"DELETE FROM {table} WHERE project_id = :p")  # noqa: S608
            rows_removed += conn.execute(statement, {"p": project_id}).rowcount
        audit.record(conn, event_type="project.purge", outcome="allowed", target_id=str(project_id))
        conn.execute(text("DELETE FROM projects WHERE id = :p"), {"p": project_id})
    log.info(
        "purged project %s: %d rows, %d object keys, %d object versions",
        project_id, rows_removed, touched, removed,
    )
    return PurgeReport(project_id=project_id, object_keys=touched, objects_removed=removed, rows_removed=rows_removed)


def purge_due_projects(engine: Engine, store: ObjectStore, limits: Limits, now: datetime, *, limit: int = 50) -> list[PurgeReport]:
    """One purge pass over the projects whose grace period has elapsed."""
    with engine.begin() as conn:
        ids = due_project_ids(conn, now, limits.project_purge_grace_seconds, limit)
    reports = []
    for project_id in ids:
        report = purge_project(engine, store, project_id, now, grace_seconds=limits.project_purge_grace_seconds)
        if report is not None:
            reports.append(report)
    return reports
