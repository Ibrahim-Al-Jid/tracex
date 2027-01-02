# Load test

Three k6 scenarios for the endpoints in [structure.md](../docs/architecture.md) section 3, with the targets
from that section written into the scripts as thresholds. k6 rather than Locust because the target rates are
constant-arrival-rate by nature ("50 status polls per second"), k6 states that directly, and the harness then needs no
Python dependency beyond the standard library for seeding.

## What is here

| File | What it does |
| --- | --- |
| `seed.py` | Builds the two archives (10 MiB and 50 MiB), registers the account, signs in, creates a project, an asset, one upload and one scan, and prints the environment the scenarios read. Standard library only. |
| `poll.js` | Status polls at 50/s: 2 minutes ramp, 8 minutes steady, 1 minute down. Threshold: p95 under 150 ms. |
| `mixed.js` | 50 polls/s, 20 report reads/s and 2 scan creations/s, each in its own arrival-rate scenario. Thresholds: polls p95 under 150 ms, reports p95 under 300 ms. |
| `upload.js` | Intent, content and finalize at 5 uploads/s of the 10 MiB archive. Threshold: finalize p95 under 2 s. |
| `lib/common.js` | The base URL, the Origin header the API allows, the session cookie, the CSRF token and the idempotency key. |

## Running it

1. Use a disposable local test stack, not production. `docker compose up -d --wait web` starts Postgres, migrations, the API and the web proxy on `http://localhost:8080`. For the idle-worker scenario, stop any running worker with `docker compose stop worker`. For the active-worker scenario, start it with `docker compose up -d worker` and check its health with `docker compose ps worker`. The worker requires a host that supports the configured bubblewrap isolation.

2. Seed once per stack:

   ```
   python loadtest/seed.py --base-url http://localhost:8080 --origin http://localhost:8080 \
       --env-file /tmp/loadtest.env
   source /tmp/loadtest.env
   ```

   The origin has to be one the API allows (`TRACEX_ALLOWED_ORIGINS`, `http://localhost:8080` in `compose.yaml`): every
   mutation checks it.

3. Run a scenario:

   ```
   k6 run loadtest/poll.js
   k6 run loadtest/mixed.js
   k6 run loadtest/upload.js
   ```

   Each run is 11 minutes. `SMOKE=1 k6 run loadtest/poll.js` keeps the same arrival rate and shrinks the clock to 15
   seconds, which is how the scripts were checked end to end before any long run.

4. Run the same scenario twice: once with the worker idle and once with it running. A Semgrep run is CPU-bound, and
   without the second run it is read as API latency.

## Rates and the rate limiter

The scenarios ask for the rates in section 3, and the limiter in `backend/src/tracex/security/rate_limit.py` is what
answers when they are above it. Per account:

| Bucket | Burst | Sustained |
| --- | --- | --- |
| `upload` (upload intents) | 30 | one per 2 s |
| `scan` (scan creation) | 10 | one per 6 s |
| `mutation` (every other mutation) | 120 | two per second |

So the upload scenario's 5 per second is above the upload bucket's sustained rate: after the first thirty, most
attempts are refused and counted as `upload_refused`. A run that measures the upload path rather than the limiter needs
either the rule raised (a decision, ADR-016) or one account per concurrent upload. The mixed scenario's 2 creations per
second is above the scan bucket's sustained rate in the same way, which is why a refusal there is counted too.

## Reading the result

- Every request carries a `name` tag, so the per-endpoint numbers are `http_req_duration{name:status}`,
  `{name:report}`, `{name:upload_finalize}` and so on, next to the whole-run `http_req_duration`.
- A threshold failing makes k6 exit non-zero. These are operational performance checks against the section 3 targets, not development-phase prerequisites.
- `scan_create_refused` and `upload_refused` count 429 responses carrying the expected quota code.
  Any other unexpected write response fails the checks threshold. Each script requires a completed write
  (create plus cancel, or a finalized upload). For an idle-worker probe only, pass `-e IDLE_WORKER=1`
  to allow zero completions. The write error thresholds still apply.
- The status scenario's poll rate is the number to watch against the pool: each poll is a few statements, and
  `docs/operations.md` says what one costs at three report sizes.

## What it does not cover

- **It has not been run on a Docker host from this repository.** The scripts and the seed were run against a local
  uvicorn and a local Postgres; the numbers they produce there are a development machine's, not a target machine's.
- Login and registration are not load-tested. They are rate limited per client on purpose (ADR-016), so a sustained
  rate would measure the limiter. The limiter itself is covered by `backend/tests/test_rate_limit_postgres.py`.
- The report reads need a published report, which needs the worker to have finished the seeded scan. With the worker
  idle the seeded scan stays queued, so `poll.js` is the only scenario that means anything in that half of the
  comparison, and `mixed.js`'s report scenario answers 409 `report_not_ready`.
- The 50 MiB archive is generated for the upload scenario but no scenario sends it: the target in section 3 is 5
  uploads per second of 10 MiB. A 50 MiB run is a one-off (`-e ARCHIVE=$ARCHIVE_50M -e ARCHIVE_DIGEST=$ARCHIVE_50M_DIGEST`).

## What a realistic load test looks like

Moved here from `docs/architecture.md` on 2 January 2027, unchanged: the plan the harness is written against.

The harness is in [`loadtest/`](../loadtest/README.md). This section is what it should prove on one instance and what
has to change before the numbers can hold; the harness has been run against a local API, not yet on a Docker host.

**The endpoints that matter, in order of expected load**

1. `GET /v1/projects/{id}/scans/{scan_id}` (status). The hottest endpoint by far: every open client polls it while a
   scan runs, so its cost multiplies by concurrency, not by scans.
2. `PUT /v1/projects/{id}/upload-intents/{intent_id}/content`. Streaming upload, bounded by `zip_max_compressed_bytes`
   (50 MiB) and by the spool's memory bound (#37).
3. `POST /v1/projects/{id}/scans`. Idempotency key, an advisory lock, a quota count, and the manifest, stage and job
   inserts: the heaviest write path per request.
4. `GET .../scans/{scan_id}/report` and `GET .../scans/{scan_id}/findings`. The report reads the stored payload and
   checks its digest; the findings list runs one evidence query per occurrence on the page.
5. `POST /v1/auth/login`. Rate limited per client, and the place where a bucket bug is a security bug (#39).

**A single-instance target worth defending**

One API instance (4 vCPU, 8 GB) with one uvicorn worker, one worker process, and Postgres with 4 vCPU:

- 50 status polls per second at p95 under 150 ms, sustained for 10 minutes, with the API's resident memory flat.
- 5 concurrent uploads of 10 MiB per second, API RSS staying within a few hundred MiB (the spool bound, not the archive
  size).
- 2 scan creations per second, no deadlocks, idempotent replays returning the same scan.
- 20 report reads per second at p95 under 300 ms.
- Error rate under 0.1 percent, and no request over 2 s.

The status poll dominates because it is the one endpoint whose load is set by users rather than by scans. These numbers
are a starting point to argue with; the useful output is the shape of the curve and the first resource to saturate.

**What has to change before those numbers can hold**

1. The status endpoint reads the coverage rows, not the report body. The route asks `coverage_records` for the
   run's rows and builds coverage from them; it reads and parses the stored body only when a run has no coverage rows,
   which is the case for a report published before those rows were written. The poll's own cost is measured in
   [the status poll's cost](../docs/operations.md): 6 statements per poll at every size when measured, 8 now that the route also
   reads agents and activity (still flat across sizes, under the cap of 10). The body's parse cost, 0.07 ms at 24 KB,
   1.02 ms at 346 KB and 4.08 ms at 1.38 MB, is paid only on that fallback, so a large report does not tax every poll;
   if the fallback ever matters, `reports` gains a `coverage` column written beside the digest and it disappears.
2. The connection pool is stated once, in `infrastructure/database/session.py:make_engine`: 5 held, 10 more allowed,
   5 seconds to wait, and the API, the worker and the purge all build their engine with it. Before that the three
   entrypoints took SQLAlchemy's defaults (15 per process, a 30-second wait) and `make_engine` was a helper nothing
   called. A request that cannot get a connection is answered `503 unavailable, retryable`. Postgres defaults to 100
   connections, 97 usable, so six saturated processes fit and seven do not; the arithmetic, the process cap and the
   alternative for when the count grows are in the connection-budget decision note.
3. The rate limiter and the idempotency records are already shared, so a second API process neither doubles a bucket
   nor replays a mutation: buckets are `rate_limit_buckets` spent with one atomic statement per check (migration 0006),
   and keys are `idempotency_records` under a transaction-scoped advisory lock. What they cost is measured in
   [the per-check budget](../docs/operations.md): one statement and 0.147 ms per check, and a second connection held while the
   request's own is open.
4. The findings list reads evidence per occurrence on the page; on a page of 200 findings that is 200 extra queries.
   Same fix as #40, applied to the list.
5. Finalize still expands the archive in memory under `zip_max_expanded_bytes` (recorded in `docs/gaps.md`), which caps
   concurrent finalizes per instance regardless of the upload path.

**How to run it.** The harness is in [`loadtest/`](../loadtest/README.md): k6 against `compose.yaml`, with the rates
above written into the scripts as thresholds. `seed.py` builds the 10 MiB and the 50 MiB archive, registers the account
and creates the project, the asset, one upload and one scan; `poll.js`, `mixed.js` and `upload.js` are the three
scenarios, each with a two-minute ramp, eight minutes of steady state and a one-minute drop. Run the same scenario once
with the worker idle and once with it running, so the API and the worker are measured separately: a Semgrep run is
CPU-bound and would otherwise be read as API latency. The README records what the harness has and has not been run
against, and how the rate limiter answers when a scenario's rate is above a bucket's sustained rate.
