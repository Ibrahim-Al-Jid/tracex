# ADR-016: Starting numeric limits

Status: accepted. Decided by the engineering lead under the product owner's instruction of 2026-12-01 ("pick the best values"). Supersedes the "provisional" status of ADR-010. The numbers have not been measured on production workloads, so they are starting values, kept in `configs/limits.json` (version `2026-12-02.starting-2`).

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
| Active reviews per account | 1 | One analyzer host at first; prevents one account from starving others. Tested under concurrency. |
| Analyzer tasks per review | 2 | One host, two concurrent sandboxes is the most the memory limit allows. |
| Model calls per review | 12 | Bounds cost per review when a real provider exists. |
| Tokens per review | 24,000 | About 2,000 per call at 12 calls: a deliberately small first budget so a cost surprise stays small. Raise after the first real runs. |
| Review wall time | 15 minutes | A user waits for this. Longer needs asynchronous notification, which does not exist. |
| Analyzer timeout | 120 s | No measurement backs it yet: only the small test trees have been run. |
| Analyzer memory (address-space ceiling, RLIMIT_AS) | 8 GiB | Measured 1 Dec 2026 with Semgrep 1.187.0: it fails at 2.4 GB and passes at 2.6 GB of address space, so the floor is about 2.6 GB. The earlier 4 GiB left too little margin and an intermittent CI failure (exit code 2, empty stderr) matched this failure exactly when reproduced. 8 GiB is about 3 times the measured floor. This is a virtual ceiling, not a cap on resident memory; resident use measured about 0.5 GB per process. |
| Analyzer processes | 256 | Raised from 64 because 64 stopped the sandbox from starting. |
| Temp upload TTL | 24 h | Uploads not finalised are deleted after a day. |
| Project purge grace | 24 h | How long a deleted project waits before the purge job removes its rows and bytes. A starting value: ADR-019 owns the real deletion period. |
| Raw diagnostics TTL | 7 days | Enough to debug a failed review. |
| Audit retention | 90 days | Starting value. It depends on the privacy decision in ADR-019. |
| Backup retention | 30 days | Starting value. Same dependency. |
| Page size | 50 default, 200 max | Keeps responses small. |
| JSON body | 1 MiB | No JSON endpoint needs more. |
| Code index file size | 1 MiB | A single JS/TS file above this is indexed as `unsupported` with a reason; minified bundles are excluded by name anyway. Added with the code index (ADR-023). |

## Consequences
- Memory, process, timeout and archive limits are exercised by tests. Token, model-call, wall-time and retention limits have no real-workload evidence yet.
- Retention values may change when ADR-019 (privacy) is decided.
- Changing any value needs this ADR updated and the file version bumped.

## Enforced or only declared (1 Dec 2026)

| Limit | State |
| --- | --- |
| zip_*, active_reviews_per_account, analyzer_* (time, memory, processes, output, scratch), lease_seconds, page_size_*, max_json_body_bytes, temp_upload_ttl_seconds, code_index_max_file_bytes, project_purge_grace_seconds | Enforced in code, and covered by tests. |
| model_eligible_file_bytes | **Declared, not enforced.** Nothing reads it yet. |
| openapi_or_policy_bytes | **Declared, not enforced.** Nothing reads it yet. |
| observations_max_bytes | **Declared, not enforced.** Nothing reads it yet. |
| observations_max_records | **Declared, not enforced.** Nothing reads it yet. |
| analyzer_tasks_per_review | **Declared, not enforced.** Nothing reads it yet. |
| model_calls_per_review | **Declared, not enforced.** Nothing reads it yet. |
| total_tokens_per_review | **Declared, not enforced.** Nothing reads it yet. |
| review_wall_seconds | **Declared, not enforced.** Nothing reads it yet. |
| raw_diagnostic_ttl_seconds | **Declared, not enforced.** Nothing reads it yet. |
| audit_retention_days | **Declared, not enforced.** Nothing reads it yet. |
| backup_retention_days | **Declared, not enforced.** Nothing reads it yet. |
| heartbeat_stale_seconds | **Declared, not enforced.** Nothing reads it yet. |
| queue_age_alert_seconds | **Declared, not enforced.** Nothing reads it yet. |

Enforcing the declared ones needs work that does not exist yet: a retention job for temporary uploads and audit rows (the project
purge job in ADR-027 is built), a real model gateway for the call and token budgets, the R2 intake for the OpenAPI and observation sizes, and monitoring for
the alert thresholds. Until then no reader may assume retention or budgets are in force.
