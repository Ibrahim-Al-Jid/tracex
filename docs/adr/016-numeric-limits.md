# ADR-016: Starting numeric limits

Status: accepted. Decided by the engineering lead under the product owner's instruction of 2026-12-01 ("pick the best values"). Supersedes the "provisional" status of ADR-010. The numbers have not been measured on production workloads, so they are starting values, kept in `configs/limits.json` (version `2026-12-25.starting-6`).

## Decision and reasoning
We kept the Blueprint's initial values. No data justifies a different number, and each one has a reason that is cheap to state.

| Limit | Value | Reason |
| --- | --- | --- |
| ZIP compressed | 50 MiB | Covers typical source repositories without build output. |
| ZIP expanded | 250 MiB | 5x the compressed cap, enough for source, small enough for the 256 MiB analyzer scratch space. |
| ZIP entries | 10,000 | Typical medium repositories stay below it; guards against archive bombs with many tiny files. |
| ZIP compression ratio | 100 | Real source compresses 3x to 10x. 100 only stops bombs. |
| Model-eligible file | 2 MiB | Larger files rarely are hand-written source and would blow the token budget alone. |
| OpenAPI or policy file | 5 MiB | Large real API descriptions reach a few MiB. |
| Observations | 10 MiB, 10,000 records | Bounds a result set that is handed to review. |
| Active reviews per account | 1 | One review at a time, so one account cannot starve the others. Tested under concurrency. |
| Analyzer tasks per review | 2 | One host, two concurrent sandboxes is the most the memory limit allows. |
| Model calls per review | 12 | Bounds cost per review when a real provider exists. |
| Tokens per review | 24,000 | About 2,000 per call at 12 calls: a deliberately small first budget so a cost surprise stays small. Raise after the first real runs. |
| Review wall time | 15 minutes | A user waits for this. Longer needs asynchronous notification, which does not exist. |
| Analyzer timeout | 120 s | No measurement backs it yet: only the small test trees have been run. |
| Analyzer memory (address-space ceiling, RLIMIT_AS) | 8 GiB | Measured 1 Dec 2026 with Semgrep 1.187.0: it fails at 2.4 GB and passes at 2.6 GB of address space, so the floor is about 2.6 GB. The earlier 4 GiB left too little margin and an intermittent CI failure (exit code 2, empty stderr) matched this failure exactly when reproduced. 8 GiB is about 3 times the measured floor. This is a virtual ceiling, not a cap on resident memory; resident use measured about 0.5 GB per process. |
| Analyzer processes | 256 | Raised from 64 because 64 stopped the sandbox from starting. |
| Temp upload TTL | 24 h | Uploads not finalised are deleted after a day. |
| Project purge grace | 48 h | The restore window: how long a deleted project can be brought back, and how long it waits before the purge job removes its rows and bytes. Decided by the product owner on 2026-12-02 (ADR-019); it was 24 h as a starting value. |
| Raw diagnostics TTL | 30 days | Enough to debug a failed review. Set by the product owner on 2026-12-05. |
| Audit retention | 365 days | Set by the product owner on 2026-12-05. It depends on the privacy decision in ADR-019. |
| Page size | 50 default, 200 max | Keeps responses small. |
| JSON body | 1 MiB | No JSON endpoint needs more. |
| Code index file size | 1 MiB | A single JS/TS file above this is indexed as `unsupported` with a reason; minified bundles are excluded by name anyway. Added with the code index (ADR-023). |
| Policy review calls per declaration | 2 | One generation for the statement, and one schema-repair attempt: the profile's own `max_repair_attempts` is 1, so two is the most one declaration can spend. |
| Policy review tokens per declaration | 4,000 | Two calls at about 2,000 tokens each, the same per-call figure the review budget already assumes. |
| Policy review calls per review | 16 | The policy review's own ceiling, held apart from the specialists' pool and the reviewer's third so no existing agent's share moves. The review's global ceiling grows by this fixed amount once, not by the number of declarations. |
| Policy review tokens per review | 32,000 | The same ceiling in tokens: eight declarations at the per-declaration share. Also a fixed addition to the global ceiling, once. |

## Consequences
- Memory, process, timeout and archive limits are exercised by tests. Token, model-call, wall-time and retention limits have no real-workload evidence yet.
- Retention values may change when ADR-019 (privacy) is decided.
- Changing any value needs this ADR updated and the file version bumped.

## Enforced or only declared (4 Dec 2026)

| Limit | State |
| --- | --- |
| zip_*, active_reviews_per_account, analyzer_* (time, memory, processes, output, scratch), lease_seconds, page_size_*, max_json_body_bytes, temp_upload_ttl_seconds, code_index_max_file_bytes, project_purge_grace_seconds | Enforced in code, and covered by tests. |
| model_eligible_file_bytes | Enforced by the D5 model context builder (a larger file is left out of the model context with an omission reason, ADR-031) and where a model request is built (`agents/models/scope.py`, ADR-033, tested at and one byte over the cap). A live review built such requests on 25 Dec 2026: three model calls on the development connection (`docs/records/live-runs/2026-12-25-e2-2-two-agents.md`), so this path runs outside tests there. No production configuration has been measured. |
| openapi_or_policy_bytes | Enforced since 24 Dec 2026 (#391): the contract route bounds its own stream with this value (`backend/src/tracex/api/routes/contracts.py`), so a document up to the cap is accepted and one past it is refused 413 naming the key (`backend/tests/test_contract_route.py`). |
| observations_max_bytes | Enforced since 25 Dec 2026 by the observation import (E1.3): the writer sums the canonical bytes of each record's cleaned content and refuses a request over this ceiling 413 naming the key and both numbers (`modules/intake/observations.py::measure`, `backend/tests/test_observation_limits_http.py`). |
| observations_max_records | Enforced since 25 Dec 2026 by the same writer, counting the records in the request before any content is measured (`backend/tests/test_observation_limits_http.py`). |
| observations_max_request_bytes | Added and enforced 25 Dec 2026 with E1.3: the raw entry cap the observations route needs at the envelope, because its body is JSON and carries the content inside an envelope. The envelope counts that route against this value instead of exempting it (`api/middleware.py::body_cap`, `backend/tests/test_observation_limits_http.py`). |
| analyzer_tasks_per_review | Enforced by the pipeline since 5 Dec 2026: `process_job` clamps the parallelism it is given to this value (`pipeline.tool_parallelism`), so a caller may ask for fewer tools at once and never more. Tested in `backend/tests/test_enforced_limits.py` (a run asking for the limit plus seven runs at the limit). The value is still 2 and no run has been measured against the memory ceiling at two at once. |
| model_calls_per_review | Enforced by the model gateway's shared review budget, as dispatched generations (retries included; counting input tokens spends no slot and no tokens). Worker integration is pending. |
| total_tokens_per_review | The gateway reserves tokens before each generation and reconciles provider-reported usage; a definitive rejection releases its reservation and an unknown outcome keeps it. The pre-call token count is charged neither tokens nor a call slot, because it produces no output. It is bounded only in the weak sense that the gateway refuses with `budget_exceeded` before counting when the request's smallest possible reservation (its output cap plus thinking allowance) no longer fits the remaining headroom; a count that goes out and comes back too large still fails at reservation. Nothing bounds how many times a caller repeats a refused request, so the review loop has to stop on `budget_exceeded`. Worker integration is pending. |
| review_wall_seconds | Enforced by the pipeline: the deadline is the run's `started_at` plus this value, checked before the source is read, before the analyzers and before the model stages. A review past it ends `failed` with reason code `review_wall_seconds_exceeded`, and a resumed attempt inherits the time already spent rather than getting a fresh window. The worker passes its own clock; a caller that passes none has no elapsed time to measure. Tested in `backend/tests/test_enforced_limits.py`. |
| raw_diagnostic_ttl_seconds | Enforced since 12 Dec 2026 by the maintenance pass: `maintenance.expire_raw_diagnostics` deletes the stored tool output past this window and clears the row's reference (`backend/tests/test_raw_diagnostics.py`), and `run_pass` calls it, which the `maintenance` service in `compose.yaml` runs every 15 minutes. |
| audit_retention_days | Read and enforced by the maintenance pass: `maintenance.drop_expired_partitions` drops the whole partitions of `audit_events` and `security_events` whose range ends before this window, and refuses to drop anything when the value is below the 30-day floor. Covered by `backend/tests/test_audit_partitions.py`. |
| heartbeat_stale_seconds | Enforced by the worker: it renews its claim at a third of the shorter of this and `lease_seconds` (`leases.renewal_interval`), so a live worker's heartbeat never reaches this age and a stale one is reclaimed by the lease that expires with it. |
| queue_age_alert_seconds | Enforced as an alert: the worker logs a warning carrying the job and its wait when a claimed job has been queued longer than this. The job still runs; the line is what makes a backlog visible, since nothing else reports queue depth. |
| policy_review_calls_per_declaration, policy_review_tokens_per_declaration, policy_review_calls_per_review, policy_review_tokens_per_review | **Declared for the access-policy specialist (P6.3), read by the policy-review planning that lands in the same pull request** (`agents/lead.py`): a declaration's share is the per-declaration pair, and the per-review pair is the ceiling the review's global budget grows by, once and fixed, so nothing is taken from the specialist pool or the reviewer's share. The per-review pair is read by `engine/run.py::_budget_ceiling`, which adds it to the run's budget once and leaves the shares the other agents are planned against untouched (`backend/tests/test_declared_observations.py`), and the per-declaration pair by the policy-review planning in `agents/lead.py`, which clamps one statement to it. |

## Work that belongs to a later phase (recorded 5 December 2026)

Every value below is loaded and validated and nothing reads it, or it is read and cannot be enforced yet, or it is
closed and says what closed it. Each line says why it is not enforced today, what will enforce it, and the phase that
carries that work: the remaining intake sizes in Phase 2, the retention job. Three values changed on 5 December 2026,
when Ibrahim Hamdy set the retention numbers, and the three model rows are enforced by a live run now; the rest stand
until the work named in the last column exists.

| Limit | Value | Why it is not enforced yet (5 Dec 2026) | What would enforce it | Phase |
| --- | --- | --- | --- | --- |
| openapi_or_policy_bytes | 5 MiB | Nothing read it on 5 Dec 2026. Enforced since 24 Dec 2026 by the contract intake, which bounds the document stream with it and refuses a document past the cap 413 naming the key (`backend/tests/test_contract_route.py`); the state table above says what enforces it. | Done. | Closed 24 Dec 2026 |
| observations_max_bytes | 10 MiB | Nothing read it on 5 Dec 2026. Enforced since 25 Dec 2026 by the observation import, which measures the canonical content bytes of the request (`backend/tests/test_observation_limits_http.py`); the state table above says what enforces it. | Done. | Closed 25 Dec 2026 |
| observations_max_records | 10,000 | Same as above: nothing read it on 5 Dec 2026. Enforced since 25 Dec 2026 by the same import, counting records before measuring content. | Done. | Closed 25 Dec 2026 |
| observations_max_request_bytes | 12 MiB | Not carried on 5 Dec 2026: the intake sizes above bound what is cleaned and stored, and a JSON request carries that content inside an envelope, so a raw cap of the content ceiling would refuse valid content plus overhead. | The envelope, which counts the observations route against this value (`api/middleware.py`). | Closed 25 Dec 2026 |
| raw_diagnostic_ttl_seconds | 30 days | Nothing read it on 5 Dec 2026. Enforced since 12 Dec 2026 by the maintenance pass (`maintenance.expire_raw_diagnostics`, `backend/tests/test_raw_diagnostics.py`); the state table above says what enforces it. | Done. | Closed 12 Dec 2026 |
| audit_retention_days | 365 days | Read by the maintenance pass, which drops the whole month partitions of `audit_events` and `security_events` that end before this window (`maintenance.expire_audit_events`, `backend/tests/test_audit_partitions.py`), so retention holds at month granularity. What is still open is anything finer: no row inside a live partition is ever deleted, and what may be deleted at all is ADR-019's decision. | A row-level retention once ADR-019 sets what may be deleted. | Later |
| model_calls_per_review | 12 | Enforced: the gateway charges every attempt to a shared review budget, and the 2026-12-06 live run spent one call of it (`docs/records/live-runs/2026-12-06-live-run-specialist-completed.md`). | Done. The budget is the enforcement, and the budget tests pin the refusal. | Phase 1, closed |
| total_tokens_per_review | 24,000 | Enforced the same way: the gateway reserves tokens per attempt and reconciles against the provider's own usage, which the 2026-12-06 live run exercised (1,595 tokens charged). | Done. | Phase 1, closed |
| model_eligible_file_bytes | 2 MiB | Enforced where a model request is built (`agents/models/scope.py`) and by the D5 context builder, and a live run has built one (`docs/records/live-runs/2026-12-06-live-run-specialist-completed.md`). | Done. | Phase 1, closed |

The two retention values were set by the product owner on 2026-12-05: raw diagnostics 30 days and audit 365 days. Both
are honoured: the audit window is read by the partition drop and the raw-diagnostic window by the maintenance pass.

Enforcing the one still open needs work that does not exist yet: row-level audit retention, which needs a decision about
what may be deleted rather than another sweep. The intake sizes are read now: `openapi_or_policy_bytes` by the contract
and policy routes, and `observations_max_bytes` and `observations_max_records` by the observation import (E1.3). The wall-clock, heartbeat and queue-age bounds are read now; see `backend/tests/test_enforced_limits.py`.
See [model gateway](../foundation/model-gateway.md) for budget behavior and worker integration status.

## Rate limiter (2026-12-02)

The request limits (per action and key: `login`, `register`, `password_reset`, `upload`, `scan`, `model_connection`,
`mutation`; the bursts and refill times are `DEFAULT_RULES` in `security/rate_limit.py`) are token buckets. Until now the
buckets lived in the memory of one API process. Two ways to make that safe without a new infrastructure service were weighed.

**Option A: keep it in process, with a guard that fails loudly when more than one API worker or instance runs.**
- For: no extra work per request, no new failure mode, nothing to clean up.
- Against: the guard cannot see the thing it guards against. A process can read its own worker count (`--workers`,
  `WEB_CONCURRENCY`), but it cannot see a second container or a second host, and a second instance is exactly the likely way that
  happens. So the guard would catch the least likely mistake and stay silent on the likely one. A check
  that only passes because it cannot look is false comfort on a control that protects sign-in. The buckets also reset on every
  restart or deploy, which hands an attacker a fresh burst.

**Option B: keep the counters in PostgreSQL, which the stack already runs.**
- For: correct for any number of workers and instances, with no guard to maintain and nothing to forget when the topology
  changes. One atomic statement spends a token, so concurrent callers cannot overspend. No new service.
- Against: one extra database round trip and write on each limited request (measured about 0.7 ms sequentially against a local
  test PostgreSQL, against about 0.002 ms in process; the real figure on a hosted database depends on network distance); a
  second pooled connection held briefly next to the request's own; requests for one hot key serialise on its row; and a
  database that cannot be reached now also stops limited routes (they would fail on their own queries anyway).

**Decision: option B**, chosen by the engineering lead on 2026-12-02 after the product owner delegated the choice ("do what is best"). The limiter is a security control, and a control that is only correct under a topology it cannot verify
is not one to ship. The cost is small next to what the request already does, and it is paid on every request in return for the
property that matters. The deciding point is that A's guard is unable to detect the case it exists for.

How it works (`PostgresRateLimiter`, table `rate_limit_buckets`, migration 0006):
- One row per (action, key). A single `INSERT ... ON CONFLICT DO UPDATE ... WHERE` statement refills from elapsed time, caps at
  the burst and spends one token; a refused call updates nothing and returns no row. A refused call keeps the refill it would
  have earned.
- Each check runs in its own short transaction, apart from the request's. A failed login rolls its request back, and the
  attempt still counts.
- Time is the database's `clock_timestamp()`, so processes on different hosts agree. Tests inject a clock.
- **Fails closed.** If the database cannot be reached the request gets `503 rate_limit_unavailable` (retryable). Failing open
  would remove the guard exactly when the system is struggling.
- The table is `UNLOGGED`: no write-ahead log, so a check is cheaper, and a crash empties it, which only refills every bucket.
  It holds no customer data and the project purge does not touch it.
- Idle buckets that would be full again are deleted by a sweep that runs by itself every 256 checks per process. A key longer
  than 128 characters is stored as its SHA-256.
- The in-process `RateLimiter` stays in the code as the reference the tests compare against; the application no longer uses it.

Tests: `tests/test_rate_limit_postgres.py`. They show two limiter objects on one database sharing one bucket (the case option A
cannot cover), 16 threads unable to overspend, a step-by-step match with the in-process reference, failed requests still
counting through two API instances, fail-closed on an unreachable database, the sweep, and long keys.

The pre-session keys take the caller from `X-Forwarded-For` only when the socket peer is named in `TRACEX_TRUSTED_PROXIES`,
so a deployment has to name its proxy; with the list empty the socket peer is used and callers behind one proxy share a bucket.
The sweep runs inside request handling rather than as a scheduled job, and per-route limits are still per action, not per route.

