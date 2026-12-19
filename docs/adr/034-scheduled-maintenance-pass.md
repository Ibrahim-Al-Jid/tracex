# ADR-034: A scheduled maintenance pass, and the retention it enforces

Status: accepted. Phase 1.1 A2 (Idempotency-Key expiry), A3 (the purge is scheduled), A4 (abandoned uploads). No schema change.

## Context

Three pieces of Phase 1.1 were built and left without a clock, and each gap was written down in
[known-gaps.md](../gaps.md) rather than hidden:

- **The purge was not scheduled.** `modules/projects/purge.py` works and is tested, and `compose.yaml` had no service that
  called it, so a deleted project's rows and bytes stayed until an operator typed `python -m tracex.worker.purge`. The
  48-hour restore window (ADR-019) was therefore a minimum with nothing behind it.
- **An abandoned upload kept its bytes forever.** An intent that received its bytes and was never finalized stayed
  `pending`. `temp_upload_ttl_seconds` stopped an expired intent from being used, and nothing removed what it had written.
- **Idempotency-Key records never expired.** A record was removed only by a project purge, and account-scoped records
  (model connections) had no removal path at all.

None of the three belongs on a request path: each is work over rows that a request already decided are finished with.

## Decision

**One entrypoint, one pass, three jobs** (`modules/maintenance/service.py`, run by `python -m tracex.worker.maintenance`,
scheduled by the `maintenance` service in `compose.yaml` every 15 minutes by default):

1. **Purge** every project whose restore window has closed, through `purge_due_projects` — the same code the operator
   entrypoint runs, so there is one implementation of the purge and one place its order is defined.
2. **Expire abandoned upload intents.** An intent that is still `pending` past `expires_at` becomes `expired`, and its
   stored object versions are deleted, unless the intent reuses bytes another artifact owns (`reuse_object_key`, ADR-028)
   or an `artifact_versions` row in the project still names that key. The row stays: it is the record of what was
   attempted, and the project purge is what removes it.
3. **Delete Idempotency-Key records past `idempotency_record_ttl_seconds`** (7 days). A key exists so a retry replays the
   first answer, which is a matter of seconds or minutes; deleting a record only means a replay after the window is a new
   request. It never changes an answer already given.

**Each job takes a bounded batch and commits in short transactions.** One pass is 50 projects, 200 intents and 1,000
records by default, all overridable on the command line. A pass that is behind does more passes; it never grows a
transaction to the size of the backlog. The intent sweep holds a row lock (`FOR UPDATE SKIP LOCKED`) so two passes, or a
pass and a project purge, do not fight over the same intent.

**The 7 days is an engineering default, not a privacy decision.** ADR-019 leaves the retention periods open. This value
is in `configs/limits.json` as `idempotency_record_ttl_seconds`, the owner can change it in one line, and the ADR-019
decision should replace it rather than confirm it.

## Consequences

- A deployment from `compose.yaml` now purges what it is told to delete, on a schedule that is visible in the compose
  file rather than inside a program. An operator can still run one pass by hand with the same entrypoint.
- Abandoned uploads stop costing storage. The bytes go at the intent's TTL, not at the project's purge, which is up to
  48 hours after a delete and never at all for a project nobody deletes.
- Replay protection has a horizon: a client retrying with a key older than 7 days gets a new request rather than the
  stored answer. Nothing in the API promises more, and a client that retries after a week is not retrying.
- The object store is reached while a transaction is open in the intent sweep. That is acceptable for one bounded batch
  in one process, and the alternative loses track of bytes if the process dies between the delete and the commit.
- What is still listed in `configs/limits.json` under `_unenforced`, and why: the three intake sizes,
  `openapi_or_policy_bytes`, `observations_max_bytes` and `observations_max_records`. They are loaded and validated
  and nothing reads them, because the intake that would is E1 work. `audit_retention_days` is read by the partition
  drop and `raw_diagnostic_ttl_seconds` by `expire_raw_diagnostics`, both in this pass.
- The pass does not touch `rate_limit_buckets`: the limiter sweeps its own idle buckets as it runs, which is cheap and
  needs the per-action rules that only the limiter holds.
