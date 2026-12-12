# ADR-019: Privacy requirements

Status: **decided**. Deletion (item 3) was decided by the product owner on 2026-12-02 and the 48-hour retention of a deleted project was
confirmed on 2026-12-04. The other four items were decided on 2026-12-06 by the product owner's delegate, acting on a delegation recorded in
this session; the record below is that decision and not a legal opinion. No legal or privacy review has happened.

## Question
What must TraceX promise about uploaded source code and account data?

## What the code does today (facts)
- Uploaded archives and snapshots are stored in a local object store. Evidence holds locators and digests, not code (Blueprint rule).
- Model-provider keys go only through the secret store.
- Audit events keep ids, event type, decision and request id, no code and no passwords.
- Retention values (ADR-016, set on 5 December 2026): temp uploads 24 h, raw diagnostics 30 days, audit 365 days, backups 35 days.
  Audit retention is enforced by the monthly partitions the maintenance pass drops, and the raw-diagnostic window by the same pass; backups are declared and unenforced.
- A project can be deleted, and the purge job that removes its rows and stored objects is built (ADR-027) and run by the maintenance pass
  every 15 minutes (ADR-034): it acts after `project_purge_grace_seconds` (now 48 h, decided below) and keeps audit and security events with the
  project reference cleared. Backups are not touched by it.
- Accounts hold an email address and a password hash (ADR-015).

## Decisions
1. **Source leaving the host.** Customer source may leave the host to a model provider only when the operator has connected their own provider
   key and the run uses agents. Rules-only mode never sends source off the host. Four provider adapters exist (openai, anthropic, gemini,
   openrouter); a scan sends source only when the account has code sharing on and the scan names a ready connection (ADR-033, ADR-037).
2. **Retention periods.** The values in `configs/limits.json` are the decision, and this ADR quotes no separate ones: temp uploads 24 h,
   raw diagnostics 30 days, audit 365 days, backups 35 days. Audit retention is enforced by the partition drop and the raw-diagnostic window by
   the maintenance pass; backups are declared and unenforced, and `docs/gaps.md` says so.
3. **Deletion.** Decided on 2026-12-02, confirmed on 2026-12-04: a deleted project is restorable for 48 hours and then deleted permanently.
   Deletion on request works through project delete, which is the same path. The purge does not reach backups; they follow
   `backup_retention_days` (35 days).
4. **Region and hosting.** Moves to Phase 6 in the [roadmap](../status.md) with the server work: no region is promised until there is a
   deployment to promise it about.
5. **Which privacy rules apply.** R1 has no users other than the operator, so user rights are recorded as not applicable until real users
   exist. Deletion on request still works through project delete. This must be revisited before the first external user.

## Deletion in detail (item 3)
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
  only; idempotent retry) and the matrix row in `docs/security.md`.

All five items are decided above. What remains is not a decision but a dependency: region and hosting wait for Phase 6, and item 5 has to be
revisited before the first external user.

The purge is scheduled: the maintenance pass runs it every 15 minutes (ADR-034), so the 48 hours is a lower bound on how long the data
exists rather than an instant, and a deployment that never starts the service purges nothing.
