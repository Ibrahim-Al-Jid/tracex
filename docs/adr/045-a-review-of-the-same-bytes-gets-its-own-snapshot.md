# ADR-045: A review of the same bytes gets its own snapshot

Status: **accepted** (8 Dec 2026). Migration `0029`; the read it depends on is `modules/inventory/service.py`.

## Context
`source_snapshots` carried a unique constraint on `(project_id, artifact_version_id, normalized_digest)`, from a time when
a snapshot was treated as a property of the artifact version: the same bytes could only ever be read once. Publishing
inserted the snapshot directly, so a second review of an unchanged input collided with the first and could not publish
its own report. A repeat review is an ordinary thing to want: the same source, a new model, a new check, a different day.

The pipeline also never set `run_scopes.snapshot_id`, so the column was null on every row. Nothing read it, which is why
nothing noticed.

## Decision
- **The constraint goes.** `0029` drops `uq_source_snapshots_project_id_artifact_version_id_norm_aca6` and adds
  `ix_source_snapshots_artifact_latest` on `(project_id, artifact_version_id, created_at, id)`. The insert in the publish
  transaction has no `ON CONFLICT` clause and needed no change.
- **The newest snapshot is the inventory.** `latest_snapshot` reads `ORDER BY created_at DESC, id DESC LIMIT 1`, so the
  inventory shows what the last run saw and an older report keeps pointing at the snapshot it read.
- **The scope is linked at publish.** The publish transaction now sets `run_scopes.snapshot_id`, so the scope a report
  was built from is named rather than implied.
- **The downgrade refuses rather than deletes.** `0029`'s downgrade re-adds the unique constraint and lets PostgreSQL
  refuse it if repeat snapshots exist. Existing history is never removed to make a rollback fit.

## Consequences
- Storage grows by one snapshot, its indexed files and its exclusions per repeat review of the same version. The purge
  path already removes a project's snapshots with the project (ADR-027).
- Two runs of the same version can now disagree in the inventory, and the newest wins, which is what a reader of the
  inventory expects and what a reader of an old report must not get: an old report names its own snapshot.
- A rollback past `0029` is not possible on a project that has been reviewed twice, by design. The migration says so in
  the code where the next person will read it.
- `run_scopes.snapshot_id` now has a writer. Nothing reads it yet; it is set so that a later reader is not handed nulls.
