# ADR-025: Project purge, and the audit trail outliving the project

Status: accepted. R1.1 A3 (project purge job). Schema change in migration 0004.

## Context
Deleting a project only changed its state: `DELETE /v1/projects/{id}` set `state='deleting'`, and every project-scoped route
answered 404 from then on. The rows, the stored object versions and the report payload stayed on disk, and a queued or running
review kept going. Blueprint 03 requires the opposite ("deletion revokes access immediately, cancels schedules/jobs, purges
object versions, caches and derived data under retention") and Blueprint 06 repeats it for delete ("stops jobs, queues purge
and records completion"). The Blueprint also forbids cascading deletes and requires the purge to walk the tables in dependency
order.

Two facts shaped the design:

- Twelve tables are append-only: a database trigger rejects UPDATE and DELETE on `artifact_versions`, `evidence`, `reports`,
  `audit_events` and the other immutable tables. A purge has to delete some of them.
- `audit_events.project_id` and `security_events.project_id` referenced `projects` with `ON DELETE RESTRICT`. Deleting the
  project row would have failed while any audit row mentioned it.

## Decision
**The purge is a job with two idempotent phases** (`modules/projects/purge.py`, run by `python -m tracex.worker.purge`):

1. Delete every stored object under `projects/{project_id}/`, plus any key the rows still name. Missing objects are fine, so a
   second run is safe.
2. One transaction deletes every project-scoped row children-first, writes the `project.purge` audit entry, and deletes the
   project row.

Objects go before rows on purpose. A crash in between leaves a project that is still `deleting` and whose rows point at missing
bytes: nothing can read it (access was revoked at delete time) and the next run finishes the job. The reverse order would leave
bytes nobody has a record of.

**Deleting a project now also stops its work** in the same transaction: queued and leased jobs become `cancelled`, and
non-terminal runs become `cancelled` with an end time. The pipeline already re-checks the run before publication, so a worker
that is mid-run stops instead of publishing into a deleted project.

**The immutable trigger gets one narrow exception** (migration 0004). A transaction that sets the local setting
`tracex.purge_project` to a project id may delete that project's immutable rows, and may let the foreign key clear a project
reference (`project_id` becoming NULL, nothing else changed). Every other UPDATE and DELETE is still rejected, and the setting
is transaction-local and set only by the purge. `tests/test_project_purge.py` proves the exception does not reach a second
project.

**Audit and security events are not deleted.** Their project reference is cleared instead (`ON DELETE SET NULL`), so the record
that a project was deleted, and by whom, survives the data it describes. The purge writes its own `project.purge` entry with
`project_id` NULL and the purged project id in `target_id`.

## Retention
`project_purge_grace_seconds` (default 24 h, in `configs/limits.json`, ADR-016) is how long a deleted project waits before the
purge touches it. The grace period is a starting value: the privacy decision (ADR-019) is still open and owns the real answer
for deletion and backup retention. Setting it to 0 purges on the next pass.

## Consequences
- A deleted project's bytes and rows disappear within one purge interval of the grace period, and a report for it returns 404
  from the moment of the delete (access) and stays 404 after the purge (the rows are gone).
- The audit trail keeps growing with rows whose project reference is NULL. Audit retention (`audit_retention_days`) is still
  declared and not enforced; a separate job owns it.
- The trigger exception is a real hole in "append-only", closed by a transaction-local setting. Any future code that can run
  `SET LOCAL tracex.purge_project` could use it, so it must stay confined to the purge module and be reviewed as such.
- Backups are untouched: they expire on their own schedule (`backup_retention_days`, also unenforced).
- Schedules and notifications do not exist yet (R4/R6), so "stops schedules" is limited to jobs and runs today.
