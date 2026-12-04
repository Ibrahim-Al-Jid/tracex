# ADR-019: Privacy requirements

Status: **partly decided**. Deletion (item 3, below) was decided by the product owner on 2026-12-02 and the 48-hour retention of a deleted
project was confirmed by the product owner on 2026-12-04. The other four items are still open. No legal or privacy review has happened.

## Question
What must TraceX promise about uploaded source code and account data?

## What the code does today (facts)
- Uploaded archives and snapshots are stored in a local object store. Evidence holds locators and digests, not code (Blueprint rule).
- Model-provider keys go only through the secret store.
- Audit events keep ids, event type, decision and request id, no code and no passwords.
- Retention starting values (ADR-016): temp uploads 24 h, raw diagnostics 7 days, audit 90 days, backups 30 days.
- A project can be deleted, and the purge job that removes its rows and stored objects is built (ADR-027): it runs after
  `project_purge_grace_seconds` (now 48 h, decided below) and keeps audit and security events with the project reference cleared. Backups are
  not touched by it.
- Accounts hold an email address and a password hash (ADR-015).

## Decisions needed
1. Is customer source code allowed to leave the host (sent to a model provider)? Today only a fake provider exists.
2. Retention periods: keep, shorten or lengthen the values above.
3. Deletion: how fast after a user asks, and does it include backups. **Decided on 2026-12-02 for the live system, see below; backups are still open.**
4. Where data may be stored (region).
5. Which privacy rules apply (the product owner has not named any).

## Decision
**Deletion (item 3), decided by the product owner on 2026-12-02.** After a user deletes a project there is a **48-hour window**
in which the owner can restore it. After that window the code, the stored objects and the reports are deleted permanently.

Confirmed by the product owner on 2026-12-04: a deleted project is retained for 48 hours and then deleted permanently. The value and
the behaviour did not change with the confirmation; it records that this is the owner's decision and not a placeholder.

How it is built:
- `project_purge_grace_seconds` is 172,800 (48 h) in `configs/limits.json`, version `2026-12-02.starting-4`. It is the single
  number for both sides of the window.
- `POST /v1/projects/{project_id}/restore` returns a project in `deleting` to `active`. Only the owner can do it. The window
  is `now < deleted_at + 48 h`; the purge acts at `now >= deleted_at + 48 h`, from the same stamp and under the same row lock, so
  the two cannot both succeed. Code: `modules/projects/restore.py`.
- Inside the window nothing is destroyed, so a restore brings back every asset, artifact, finished run, finding, report and
  stored byte exactly as it was. What the delete cancelled stays cancelled: queued and leased jobs and unfinished runs are not
  revived, and the owner starts a new scan.
- After the window the restore is refused with `410 restore_window_closed` (the project is still `deleting`, nothing changes).
  Once the purge has run the project is gone and the same call is the usual `404 not_found`. A project that is another
  account's, never existed or is not deleted is also `404`, so the route reveals nothing about other accounts.
- Restoring writes a `project.restore` audit event. A restored project that is deleted again gets a new 48-hour window from the
  second delete.
- Two deletes that arrive together are one deletion: the state change is conditional on `active` and takes the row lock, so
  one caller moves the project and answers `202` while the other finds it already gone and answers `404`, with one audit
  entry. A retry with the same idempotency key is the replay instead (ADR-026).
- The purge itself is unchanged (ADR-027): objects first, then rows, audit events keep their rows with the project reference
  cleared.
- Tests: `tests/test_project_restore.py` (delete then restore inside the window returns the project and its artifacts; delete,
  wait past the window, then restore is refused and the purge still removes every row and object; the boundary instant; owner
  only; idempotent retry) and the matrix row in `docs/security/authorization-matrix.md`.

Still open, and not decided by this record: whether source code may leave the host for a model provider (item 1), retention
periods (item 2), whether deletion reaches backups (the 30-day backup value in ADR-016 is untouched and the purge does not
touch backups), where data may be stored (item 4) and which privacy rules apply (item 5).

Not built: nothing schedules the purge job yet (`docs/foundation/known-gaps.md`). Until it is scheduled a deleted project is
purged only when an operator runs it, so the 48 hours is a lower bound on how long the data exists, not a promise of when it goes.
