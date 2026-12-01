# ADR-016: Starting numeric limits

Status: accepted. Decided by the engineering lead under the product owner's instruction of 2026-12-01 ("pick the best values"). Supersedes the "provisional" status of ADR-010. The numbers have not been measured on production workloads, so they are starting values, kept in `configs/limits.json` (version `2026-12-01.starting-1`).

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
| Analyzer memory | 4 GiB | Raised from 1 GiB during the foundation because 1 GiB made Semgrep fail. |
| Analyzer processes | 256 | Raised from 64 because 64 stopped the sandbox from starting. |
| Temp upload TTL | 24 h | Uploads not finalised are deleted after a day. |
| Raw diagnostics TTL | 7 days | Enough to debug a failed review. |
| Audit retention | 90 days | Starting value. It depends on the privacy decision in ADR-019. |
| Backup retention | 30 days | Starting value. Same dependency. |
| Page size | 50 default, 200 max | Keeps responses small. |
| JSON body | 1 MiB | No JSON endpoint needs more. |

## Consequences
- Memory, process, timeout and archive limits are exercised by tests. Token, model-call, wall-time and retention limits have no real-workload evidence yet.
- Retention values may change when ADR-019 (privacy) is decided.
- Changing any value needs this ADR updated and the file version bumped.
