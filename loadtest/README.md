# Load test

Three k6 scenarios for the endpoints in [structure.md](../docs/foundation/structure.md) section 3, with the targets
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

1. Use a disposable local test stack, not production. `docker compose up -d postgres api` starts Postgres and the API on `127.0.0.1:8000`. For the idle-worker scenario, stop any running worker with `docker compose stop worker`. For the active-worker scenario, start it with `docker compose up -d worker` and check its health with `docker compose ps worker`. The worker requires a host that supports the configured bubblewrap isolation.

2. Seed once per stack:

   ```
   python loadtest/seed.py --base-url http://127.0.0.1:8000 --origin http://localhost:8080 \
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
- `scan_create_refused` counts creations that were not accepted. One account may hold one active review
  (ADR-016, `active_reviews_per_account`), so the mixed scenario creates and cancels immediately; a refusal means a
  previous scan had not closed yet, not that the write path failed.
- The status scenario's poll rate is the number to watch against the pool: each poll is a few statements, and
  `docs/foundation/status-poll-cost.md` says what one costs at three report sizes.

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
