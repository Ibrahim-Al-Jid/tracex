# ADR-028: Digest pinning and reuse of stored bytes at upload finalize

Status: accepted. Phase 1.1 A4 (upload finalize hardening). Schema change in migration 0005.

## Context
The reference spike already checked size and digest on the content PUT and validated the archive on finalize, but three things
were missing, and the Blueprint names all three:

- **Digest pinning.** Blueprint 06 lists "upload version race: pin finalized version and hash; reused upload URL cannot change
  reviewed bytes", and REQ-003 says the same. The spike recorded the digest the client declared on the intent instead of
  recomputing it from the bytes it would review.
- **Cross-project artifact rejection.** An intent is project-scoped, but nothing tested that an intent from another project (or
  another account) is refused at both the content PUT and finalize.
- **Reuse of stored bytes.** Identical bytes were written once per upload, so the same archive uploaded twice cost twice the
  storage, even though the object store is immutable and content-addressed by digest.

## Decision
**Finalize re-reads the stored object version and recomputes the digest and size.** The intent's declared values are a claim to
check, never a fact to record. A mismatch rejects the archive (`digest_mismatch`), as does a missing object (`object_missing`).
The artifact version records the recomputed digest, and the object version it names is immutable, so the reviewed bytes cannot
change afterwards: a second PUT to the same intent answers 409 once it is finalized.

**Every rejection closes the intent** (`state='rejected'`), records `upload.reject` with the reason code, and cannot be retried.
The reason code is in the audit target (`<intent_id>:<code>`), which keeps the audit row free of archive content.

**Bytes are reused inside a project, never across projects.** On the content PUT, if the project already holds an artifact
version with the same digest, the intent records where those bytes already are (`reuse_object_key` / `reuse_object_version`) and
nothing is written. Finalize then pins the existing object version and marks the artifact version `reused: true` in its
provenance. The lookup is scoped by `project_id`, so one project's bytes never satisfy another project's upload.

**`artifact_versions` is unique per artifact instead of per project** (migration 0005). Two artifacts whose bytes are identical
now reference one stored object version, so the same `(object_key, object_version)` legitimately appears on more than one row.
The uniqueness that matters - one version row per artifact and object version - is kept.

## Alternatives rejected
- *Copy the bytes under the second intent's own key and delete the duplicate at finalize.* Writes bytes that are thrown away,
  and a failure between the row insert and the delete leaves an orphan.
- *Point both artifacts at one version row.* Artifact versions are immutable, so the row's `artifact_id` cannot be rewritten.
- *Keep the per-project unique key and deduplicate only within one artifact.* That is what the spike did; it does not reuse
  anything across the two uploads of the same archive, which is the case that costs storage.

## Consequences
- One stored copy of identical bytes per project, and the artifact version says whether it was reused.
- `upload_intents` gains two nullable columns with a CHECK that they are set together; the object store is unchanged.
- A purge deletes each object key once, which it already did: it collects keys, not rows.
- The per-project unique constraint is gone. Nothing depended on it except the spike's own insert.
- The archive limits are unchanged and now asserted as the approved numbers (50 MiB compressed, 250 MiB expanded, 10,000
  entries) with one negative test per rejection in `tests/test_upload_hardening.py`.
