# Operations

Running it: the runbook and its probes, the images and the compose stack, the checks that need a key or a real
deployment, the connection and cost budgets, and the image scan. Every page here is about a running system rather than
about the code in the abstract, and each one says what was verified and what was not.

## Runbook: probes, correlation ids, alerts, metrics

Written 4 Dec 2026. Everything here was run on a Linux host against a local API and PostgreSQL unless it says otherwise.

### Probes
- `GET /v1/health/live`: the process answers. Never touches the database, so a database outage does not look like a dead API.
- `GET /v1/health/ready`: 200 when the database answers `SELECT 1`, 503 `{"status":"not_ready"}` otherwise. Use this for load balancer and deploy gates.
- `GET /v1/health`: same as live. Kept for existing probes (the compose healthcheck).

### Correlation ids
- nginx sets `X-Request-Id` on every proxied request. The API keeps an incoming id that matches `[A-Za-z0-9_.-]{8,64}` and replaces anything else, then returns it in the response header, the error body, every log line and every audit row for that request.
- The worker has no inbound request. It sets `job-<job id>` for the whole job, so one job's log lines share one id. The request that created a job stores its id in `jobs.request_id` (migration 0021, nullable; jobs created before it, and jobs created outside a request, have none). The worker logs one `job claimed` line carrying it, and the `queue_age` alert names it, so a stuck job leads back to the request that made it.

### Alerts
`python -m tracex.worker.alerts` prints one JSON line per firing alert and exits 1 if any fire. Run it from a scheduler every minute and page on a non-zero exit.
- `queue_age`: the oldest queued job is older than `queue_age_alert_seconds` (300).
- `worker_heartbeat`: a leased job has no heartbeat for longer than `heartbeat_stale_seconds` (60).
Both read the `jobs` table, so they fire even when the worker is the thing that is down.

These two are the queue-age and worker-heartbeat signals, and neither is a metric: an alert that reads the queue is evidence of what the database holds at that moment, while a metric is what a process last reported.

The compose file runs it as the `alerts` service (`python -m tracex.worker.alerts --watch`). It checks every `alert_interval_seconds` (60). It prints one JSON line when an alert starts firing, again every `alert_repeat_seconds` (900) while it keeps firing, and when it clears, so a stuck queue is one line and not one per minute. A check that fails (for example the database is down) is logged and retried; it does not stop the service.
- **Chosen path: the container log** (`docker compose logs alerts`). It costs nothing and always works, but nobody is paged by it. Whoever runs the stack must watch it or forward it.
- **Optional webhook:** set `TRACEX_ALERT_WEBHOOK_URL` and each event is also posted there as JSON. It must be `https`, or `http` to localhost. The URL is treated as a secret (it often carries a token) and is never logged; a failed post is logged without it.
- **No pager is chosen.** A paid pager is a product-owner decision and nothing was assumed. The one-shot form (`python -m tracex.worker.alerts`, exit 1 when anything fires) still works from any external scheduler; it builds no tracker, so it keeps no state and prints every firing alert on every run, unlike the watcher above.
- Tested without Docker: the watch loop, repeat and clear behaviour, the webhook against a local receiver, and a dead database. Not tested: the `alerts` compose service starting in a real stack.

### Metrics
In-process only (`tracex.infrastructure.observability.metrics`): `http_request_seconds{method,status_class}`, `job_queue_age_seconds`, `job_duration_seconds{outcome}`, each with count, sum, p50 and p95 over the last 1000 samples. There is no scrape endpoint and no exporter, so nothing leaves the process yet.

Labels are bounded by construction rather than by convention: `metrics.py` refuses a label name in `FORBIDDEN_LABELS` (`project_id`, `account_id`, `run_id`, `request_id`, `user`, `path`), refuses a label name that looks sensitive, and refuses any label value that does not match `[A-Za-z0-9_.:-]{1,64}`, so a status class or a job outcome is the only kind of value that can reach a label. `job_queue_age_seconds` is recorded when a worker picks a job up, as the wait that job actually saw, so it is an observation and not a live gauge; a queue that is stuck with no worker picking anything up is the alerts service's question, not this metric's. Not exported as a metric yet, though recorded per run: per-stage timing as `stage_runs` timestamps, analyzer time as `resource_usage.elapsed_ms`, provider wait, tokens and cost as `model_usage` rows (also carrying the error code and never the provider's message), tool failure reasons in the run checkpoint, with their facts only in the log line, cache hits as checkpoint usage rows, and maintenance pass counts in its log line.

### Operating stats
`python -m tracex.worker.stats` prints one JSON report from `stage_runs`, `resource_usage`, `model_usage`, `jobs` and `review_runs` (read only to date the scan request for time to first usable result, so queue wait counts): stage timing, resource and model use, job outcomes, and that time to first usable result. It only reads. Run it on demand or from the same scheduler as the alerts. It reports what the tables hold, tool cache hits, misses and hit rate per tool included, from the `cache_hit:` and `cache_miss:` rows a review writes when the cache is on.

### Smoke test
`scripts/smoke.sh <base-url>` runs 11 checks and creates nothing. The request id check accepts any well-formed id, because the web proxy sets its own; a server that echoes a malformed id still fails. The script was reviewed with shellcheck and run against a stand-in server in four modes (echoing, proxy-style, echoing everything, no id); it has not run against the real nginx here. CI runs it in the `docker` job against `http://localhost:8080`. For staging: `scripts/smoke.sh https://<staging host>` after each deploy; a deploy is not accepted until it prints `SMOKE OK`.

### Backup and restore
`scripts/backup_restore_smoke.sh 'postgresql://user:pass@host:5432/tracex' /data/objects` dumps the database, restores it into a scratch database beside it, compares the row count of every public table and checks the object archive, then drops the scratch database. It never writes to the live database. Use the `pg_dump` that matches the server's major version (a mismatch is refused by pg_dump). It handles table names with spaces (an earlier version split them on spaces and failed). Row counts are only stable on a quiet database: a busy one can differ between the dump and the check. CI now runs it in `migration-rollback` against the migrated schema (an empty database, so it proves the mechanics and the schema, not production data); that step's first run is on a PR. Row counts show that data came back, not that it is correct. `backup_retention_days` (35, set 2026-12-05) is still declared but not enforced; nothing creates or prunes backups on a schedule.

### Container image scan
`scripts/image_scan.sh` (pinned Trivy, checksum-verified) lists fixable HIGH and CRITICAL findings in the four images the stack uses. CI runs it as a step of the `docker` job, in report mode, and shows the table in the job summary. It does not block a merge until `TRACEX_IMAGE_SCAN_GATE=1` is set. See the `image-scan` step in `.github/workflows/ci.yml`. At the first local run the base images had fixable findings (python:3.12-slim 7, postgres:16 34, node:22-slim 37, nginx:1.27-alpine 80). The web image moved from `nginx:1.27-alpine` to `1.30-alpine`, which scans at 13 with none critical; the Dockerfile now starts from `nginx:1.31-alpine`, which has not been measured.

### CI file checks
`python scripts/lint_ci_files.py` parses the workflow and compose file, rejects repeated keys and runs `bash -n` on every `run:` block. CI runs it with shellcheck first, because an invalid workflow file means no job runs at all.

### Staging (not done, last step)
Hosting is the last step of the sequence (see the Blueprint, delivery, "Sequence change"). Blocked on the hosting decision (ADR-018, a cost number from the product owner). Nothing paid is started. When approved: deploy the compose stack, set `TRACEX_COOKIE_SECURE=true`, `TRACEX_ENVIRONMENT` to anything but `development`, a real SMTP relay, `TRACEX_ALLOWED_ORIGINS` to the staging origin, `TRACEX_TRUSTED_PROXIES` to the real proxy network, `--no-proxy-headers` on uvicorn if the proxy ends up on the same host as the API (see Deployment notes below), then run the smoke test and the backup smoke.

## Docker and compose: what is verified and what is not

### Run (PowerShell on Windows, Docker Desktop running)
```powershell
.\start.ps1                 # builds, starts, waits until healthy. Opens nothing; browse to http://localhost:8080
.\stop.ps1                  # containers and network removed, database and uploads KEPT
.\stop.ps1 -DeleteData      # also deletes database and uploads, after you type DELETE
docker compose logs api     # when something fails
```
`start.sh` and `stop.sh` are the same scripts for macOS, Linux, WSL and Git Bash (`./stop.sh --delete-data`).
`start.ps1` creates `.env` with a random `TRACEX_SESSION_SECRET` once and never overwrites it.

### Trusted proxy network
The API believes `X-Forwarded-For` only from the proxies named in `TRACEX_TRUSTED_PROXIES`, and `compose.yaml` names the `edge` network (172.30.0.0/24) that only the web container reaches the API from. That is what keeps rate-limit buckets per client instead of per proxy: with nothing trusted the API keys every login on nginx's own address, so one bucket would be shared by every client, and with everything trusted any client could pick its own bucket. A deployment outside this compose file has to set the same variable to its own proxy network, and leaving it empty is safe but coarse. One more thing decides whether that list can do its job: uvicorn rewrites `request.client` from the same header when its socket peer is loopback, before the API reads it, so a loopback proxy has to be started with `--no-proxy-headers`. The Deployment notes below say why.

### Verified in CI (Linux runner)
The `docker` job in `.github/workflows/ci.yml` exercises the stack end to end on every pull request and push:

1. `docker compose build` for the API image and the web image (Dockerfile steps, the Python install from the lockfile, `npm ci` and the web build inside the image, the nginx config).
2. `docker compose up --detach --wait`: PostgreSQL healthy, the `migrate` one-shot exits 0, the API starts under uvicorn and passes its healthcheck, nginx serves the web app.
3. Over HTTP through the web container at `http://localhost:8080`, with `Origin: http://localhost:8080`: `GET /v1/health`, register, log in with a cookie jar, then `GET /v1/session` with the cookie. That covers the Origin check, the session cookie and the nginx proxy to `api:8000`.
4. `docker compose down --remove-orphans`, then `up --detach --wait` again and log in again: the account survived, so stopping does not lose the database volume.
5. `docker compose down --volumes --remove-orphans` at the end, and on failure the job prints `docker compose ps -a` and the last 200 log lines.

Status: the job runs on every pull request and every push to main, so its current result is the `docker` check in the Actions tab, not a figure written here. It first passed on 1 Dec 2026 after one real failure (described below).

The defect it caught: the API Dockerfile copied a `policies/` directory that existed only as empty folders on the authoring host and was never committed, so the image build failed with `"/policies": not found`. Nothing reads that directory; the copy was removed and the build passed.

### NOT verified
- The worker image and service were not run by their author (no Docker host). The `docker` CI job builds the image, starts the service and runs `scripts/docker_scan_smoke.sh`; it passed on the Linux runner after the healthcheck was fixed (the sandbox in it had no `/lib64`). Nothing has run it on Windows, macOS or a production host.
- `start.ps1` and `stop.ps1` on Windows: never executed. PowerShell is not available on the authoring host or on the CI runner, so the Windows behaviour of those two scripts is unverified.
- `start.sh` and `stop.sh` themselves: the CI job runs the same `docker compose` commands, not the scripts.
- The `api` and `maintenance` services share the `data` volume. On a first create, the image's pre-made `/data/objects` and `/data/secrets` were copied into the volume by both containers at once and one failed with "mkdir ... secrets: file exists" (CI run 47296657909 on `f73789f`). The image now ships an empty `/data` owned by the service user, the stores create `objects` and `secrets` themselves, and `maintenance` waits for a healthy `api`. The `docker` CI job now cold-starts the stack three times on a fresh volume before the smoke test. Not run on a Docker host from here: the fix is checked only by `docker compose config` in CI and by that job.
- Volume ownership when the named volume already exists with different ownership (first create is covered by the CI run).

### The worker
`worker` is in the stack (`backend/Dockerfile.worker`): the API's Python install plus bubblewrap, the analyzer binaries in `/opt/sg` at the versions and digests `catalog/tools/*.json` pins (the image sources the generated `tool-pins.env`, so it cannot install a tool the record does not name), and the pinned advisory snapshot. It claims scan jobs and runs the analysers in bubblewrap, so a scan started in the web app now finishes through Docker. Before this the stack had no worker and every scan stayed queued.

What it costs in isolation. bubblewrap has to create user, mount and PID namespaces and mount `/proc`. Docker's default seccomp profile, AppArmor profile and masked `/proc` paths forbid that, so the `worker` service (only it) sets `seccomp=unconfined`, `apparmor=unconfined` and `systempaths=unconfined`. It is not privileged and has no added capabilities. The analysers still run inside bubblewrap's own namespaces with no network, but the container around the worker is weaker than Docker's default. A custom seccomp profile that allows only the namespace calls would narrow this; it is not written. Run this stack on a development machine, not on a shared host, until it is.

The worker's healthcheck starts the same bubblewrap sandbox. A host that cannot (user namespaces disabled, or Ubuntu 24.04's `kernel.apparmor_restrict_unprivileged_userns=1`, which the CI job turns off) shows the worker as unhealthy and `up --wait` fails, instead of scans that never finish.

`scripts/docker_scan_smoke.sh http://localhost:8080` registers an account, uploads the positive fixture, starts a scan, waits for it and checks the report holds WK-001. It fails when no worker runs. The `docker` CI job runs it.

The `maintenance` service is **required**, not housekeeping: `audit_events` is partitioned by month (migration 0023),
so a month with no partition refuses every audited insert - a sign-in among them - and `GET /v1/health/ready` answers
`503` naming the missing partition while that is true (TX-039). The pass creates the current month and the two after it,
which is why the probe can name the fault instead of the service failing on use. The `maintenance` service is in the
stack and needs nothing from the host: one `python -m tracex.worker.maintenance`
pass every `TRACEX_MAINTENANCE_INTERVAL_SECONDS` (900 by default), which purges projects whose restore window has
closed, expires abandoned upload intents and deletes Idempotency-Key records past their retention (ADR-034). The
service is built and started with the rest of the stack by the `docker` CI job on every pull request (`docker compose build`, then `up --detach --wait`). That job does not check what a maintenance pass deletes.

## Deployment notes: three things a deployment has to know

Found while re-reading the auth and identity path in stage 1 of the backend restructure (9 December 2026). One is a hole
a deployment closes with a command-line flag; two are tradeoffs that were accepted on purpose and are pinned by tests.
No code changed for any of them, and none of the three came in with a recent change: the first is uvicorn's own default,
and the other two have been the shipped behaviour since accounts existed.

### uvicorn rewrites the caller before the application sees it

The locked uvicorn is 0.55.0. In that version `uvicorn/config.py` declares `proxy_headers: bool = True`, and
`forwarded_allow_ips` defaults to the `FORWARDED_ALLOW_IPS` environment variable or `127.0.0.1,::1`. With those defaults
uvicorn puts `ProxyHeadersMiddleware` in front of the app and rewrites `request.client` from `X-Forwarded-For` before
any application code runs.

That matters because the rate limiter keys pre-session buckets on `request.client`: `client_key` in
`backend/src/tracex/security/rate_limit.py` believes `X-Forwarded-For` only when the socket peer is in
`TRACEX_TRUSTED_PROXIES`. Where the API's socket peer is loopback (a same-host nginx or Caddy, a sidecar, an SSH
tunnel), uvicorn has already replaced the peer with whatever the caller sent, so `client_key` sees an address the caller
chose and keys the login, register and password-reset buckets on it. A caller who sets the header then gets a fresh
bucket per request, which is the bypass the trusted-proxy list exists to prevent.

Pass `--no-proxy-headers` to uvicorn wherever the API is not behind a loopback proxy. With the flag uvicorn leaves
`request.client` as the socket peer, `TRACEX_TRUSTED_PROXIES` decides what the header is worth, and the chain is walked
the way the section above describes.

The compose stack in this repository does not need the flag and does not set it. There the API's peer is the `web`
container on the `edge` network (172.30.0.0/24), not loopback, so uvicorn leaves the peer alone, and `compose.yaml` names
that network in `TRACEX_TRUSTED_PROXIES`, which is what lets the API read the header itself. A deployment that puts a
proxy on the same host or in the same network namespace as the API is the case the flag is for. It is all-or-nothing: a
loopback deployment cannot keep uvicorn's rewrite and repair it afterwards with `TRACEX_TRUSTED_PROXIES`, because by the
time the application looks, the peer is already the caller's claim.

Nothing in this repository passes the flag, so no test covers the difference. The default was read from the pinned
version rather than assumed.

### Registering an account says whether the address is taken

`service.register` answers `409` with the code `email_taken` and the message "An account with this email already
exists." (`backend/src/tracex/modules/identity/service.py`), while login answers one message for a wrong password and for
an unknown address, and password reset answers the same `202` for both. Registering is therefore a way to learn whether
an address has an account here. It is rate limited per caller on the `register` bucket. Closing it means either
answering success for an address that cannot be created or deferring the refusal to the mail, which is a signup-flow
decision and not a bug fix. Accepted as a signup tradeoff, recorded with that reason and not changed. ADR-049 already
records it as an existing channel when it adds a username to the same `409` ("which the email already could through the
same `409`"), so this is not a new finding: it is written here because a deployment has to know it.
`backend/tests/test_auth_password.py` pins the answer.

### Password reset answers the same body and does different work

`POST /auth/password-reset/request` answers `202` with `{"status": "accepted"}` for every address. For an active
account it writes a token row and an audit row; for an unknown, disabled or malformed address it writes nothing and
returns (`service.request_reset`). The body is identical and a delivery failure does not change it, so the answer does
not enumerate. The work does: a caller who measures the response can tell the two paths apart, because one does two
inserts and the other does none. Accepted, recorded with that reason, and not changed: closing it means either issuing a
token for an address with no account or making the unknown path do work it has no reason to do, and both change
behaviour this batch is not allowed to touch. `backend/tests/test_auth_password.py` pins the identical body and the
delivery asymmetry.

## Live checks: the ones that need a key or a deployment

Every check in this repository that needs a credential: where it lives, how to run it, what a pass proves, and where
its output goes. None of them runs on this side. A credential lives with the person who owns it, the run happens where
the key is, and what comes back is recorded here rather than pasted into a conversation.

### Recording a run

```sh
python scripts/record_live_check.py --name <slug> -- <command>
```

It writes `docs/records/live-runs/<date>-<slug>.md` with the date, the commit the check ran against, the command,
the exit code, how long it took and the output, and it replaces anything shaped like a credential before writing. It
returns the check's own exit code, so a failing run is recorded and still fails. The backend's tests are run from
`backend`, so a recorded run looks like this:

```sh
python scripts/record_live_check.py --name openrouter-gateway -- \
    sh -c 'cd backend && python -m pytest tests/test_model_gateway_live.py -k openrouter -q -rs'
```

### The checks

| Check | Test file | Needs | A pass means |
|---|---|---|---|
| Catalogue model ids | `backend/tests/test_model_catalogue_live.py` | `TRACEX_TEST_<PROVIDER>_API_KEY` | every model id the catalogue names for that provider is one the provider lists |
| Model gateway | `backend/tests/test_model_gateway_live.py` | the same keys | the key verifies, one bounded generation completes, and a duplicate request is refused without a second call |
| One real scan | `backend/tests/test_r16_live_opt_in_scan.py` | a provider key, Semgrep at `TRACEX_ANALYZER_TOOL_ROOT`, `bwrap` | a scan that names a ready connection finishes with a `model` block and charged tokens, and the same account's scan that names none runs no model |
| AWS Secrets Manager | `backend/tests/test_aws_secret_store_live.py` | AWS credentials, `AWS_REGION`, `TRACEX_TEST_AWS_SECRET_PREFIX` | a secret round-trips, a secret scheduled for deletion reads as a permanent miss, and an unknown reference reads as a permanent miss |
| GitHub App intake | `backend/tests/test_github_live.py` | `TRACEX_LIVE_GITHUB_APP_ID`, `TRACEX_LIVE_GITHUB_INSTALLATION_ID`, `TRACEX_LIVE_GITHUB_KEY_FILE` | the installation is read-only and active, a pinned snapshot normalises to identical bytes twice, an unknown ref is a `RefNotFound` |

Every one of them skips without its variables, so the default test run is unaffected. `-rs` prints why a case skipped.

The GitHub check has its own page with the App id, the installation id and what was checked without the key:
[github-live-check.md](foundation/github-live-check.md).

#### A free OpenRouter model

A free OpenRouter endpoint is not zero-data-retention, and the shipped request requires it, so a free model answers
404 "No endpoints found matching your data policy". The gateway check can still use one, without changing the shipped
policy: `TRACEX_TEST_OPENROUTER_MODEL` (with `TRACEX_TEST_OPENROUTER_UPSTREAM`) names a model the catalogue does not
carry, and `TRACEX_TEST_ALLOW_NO_ZDR=1` builds the adapter for that run without the requirement. Both are read only by
`backend/tests/test_model_gateway_live.py`; nothing in the application, the catalogue or a request can reach them.
The application has a separate development-only path for the real-model journey, with its own `TRACEX_E2E_*` names:
[real-model-journey.md](foundation/real-model-journey.md).

### Recorded runs

- [2026-12-04, OpenRouter gateway](records/live-runs/2026-12-04-openrouter.md): run by Ibrahim's side with their own key. An
  inference key verifies with the committed code, and generation, the bounded budget and the duplicate guard work
  against a real endpoint; free endpoints needed the zero-data-retention requirement off, which is why the record says
  what it took to run.
- [2026-12-04, OpenRouter gateway, on PR #155](records/live-runs/2026-12-04-openrouter-gateway.md): the same checks rerun by
  Ibrahim's side against `e56320d`, all three passing on `nvidia/nemotron-3-ultra-550b-a55b:free` with the test-only
  opt-out above: key verification, a bounded generation with usage recorded, and the duplicate refusal making one call.
- [2026-12-04, OpenRouter live retry, three runs](records/live-runs/2026-12-04-openrouter-live-429-retry-pr160-run0.md):
  the same four cases three times on PR #160 with `nvidia/nemotron-3-ultra-550b-a55b:free` and the test-only opt-out;
  [run 1](records/live-runs/2026-12-04-openrouter-live-429-retry-pr160-run1.md) and
  [run 2](records/live-runs/2026-12-04-openrouter-live-429-retry-pr160-run2.md) are the other two. No 429 arrived, so the
  wait was never exercised live and its rule is tested with a fake clock instead. Two of the three runs failed one
  case with `malformed_response`: the model reasons before it writes, and a 16-token ceiling left empty content with
  `finish_reason=length`, which is the test's ceiling and not the adapter's answer. The live prompt now asks for 256
  tokens.
- [2026-12-04, PR #160 on `70d9c10`, three nemotron runs](records/live-runs/2026-12-04-pr160-70d9c10-nemotron-run1.md): all
  four cases passed in each of three consecutive runs (5.20 s, 4.69 s, 7.61 s) on
  `nvidia/nemotron-3-ultra-550b-a55b:free`, which is what the 256-token prompt above was changed for;
  [run 2](records/live-runs/2026-12-04-pr160-70d9c10-nemotron-run2.md) and
  [run 3](records/live-runs/2026-12-04-pr160-70d9c10-nemotron-run3.md) are the other two. The test-only no-ZDR opt-out was on
  in all three, as a free endpoint requires, so they prove the adapter and the cases against a real endpoint and say
  nothing about the policy the product ships with.
- [2026-12-04, PR #160 on `036b7c1`, gemma run](records/live-runs/2026-12-04-pr160-gemma-run1.md): the one run that met real
  429s, on `google/gemma-4-31b-it:free`. Verification and the wait passed; generation and the duplicate refusal ended
  `rate_limited` after the wait spent about 43 s per case and reached its one-minute deadline without the pool
  freeing. So the wait was exercised against a real 429 and did not hang, but it was not observed recovering: the
  attempt count is inferred from the timing, not printed. One run of one free model is a small sample, and a retry
  that recovers under contention is still unobserved.

### What was checked without a key

- **Catalogue ids, 4 Dec 2026.** Each id was checked against the provider's own documentation rather than a reseller
  or an aggregator: `gpt-5.4-mini` is the model id on
  [OpenAI's model page](https://platform.openai.com/docs/models/gpt-5.4-mini) (default snapshot
  `gpt-5.4-mini-2026-03-17`, Responses endpoint supported); `claude-haiku-5-5` is the Claude API ID on
  [Anthropic's models overview](https://platform.claude.com/docs/en/models/overview); `gemini-3.5-flash-lite` is the
  model code on [Google's model list](https://ai.google.dev/gemini-api/docs/models), and
  [the thinking guide](https://ai.google.dev/gemini-api/docs/thinking) lists `minimal` for it, which is the catalogue's
  `thinking_level`; `openai/gpt-5.4-mini` is served on
  [OpenRouter](https://openrouter.ai/openai/gpt-5.4-mini) with OpenAI as a listed upstream, which is the catalogue's
  `openrouter_upstream`. Prices came from the same providers' pricing pages on the same day; see
  [model-gateway.md](foundation/model-gateway.md). This is a documentation check, not a live one: it proves the ids exist and are
  spelled as the provider spells them, not that a key can reach them, which is what the catalogue check above does.
- **Catalogue prices, 4 Dec 2026.** Each rate in [the catalogue](../configs/model-profiles.json) was read from the
  provider's own pricing page rather than a reseller or an aggregator. [OpenAI's pricing
  page](https://platform.openai.com/docs/pricing) lists `gpt-5.4-mini` at $0.75 in / $4.50 out per million for short
  context (up to 272,000 input tokens; the flex and priority tiers are cheaper and dearer, and the catalogue carries
  the standard rate). [Anthropic's pricing
  page](https://platform.claude.com/docs/en/about-claude/pricing) lists Claude Haiku 5.5 at $0.10 / $0.50 per MTok for
  prompts up to 100,000 tokens and $0.50 / $2.50 above that; the catalogue carries the up-to-100k rate, and a prompt
  that crossed the threshold would cost more than the recorded cost says. [Google's pricing
  page](https://ai.google.dev/gemini-api/docs/pricing) lists `gemini-3.5-flash-lite` at $0.30 in / $2.50 out, output
  including thinking tokens. [OpenRouter's model page](https://openrouter.ai/openai/gpt-5.4-mini) lists $0.75 / $4.50
  and OpenAI among the providers it routes to, which is the catalogue's `openrouter_upstream`; its Azure route is
  $0.825 / $4.95 and is not the one the catalogue pins. No rate here is marked unverified: each was read on the page
  named on the date named. A provider that changes a rate is a catalogue edit, not a code change.
- **AWS store error shapes.** The mapping is pinned against stubbed Secrets Manager answers in
  `backend/tests/test_aws_secret_store.py`: a secret scheduled for deletion and an unknown reference read as permanent
  misses, an `AccessDeniedException` reads as a refused permission, and anything else reads as an outage. What the real
  service answers is unverified until the live check runs.
- **Running the ones that need no key.** `make no-key-checks` runs the checks above that need no credential (ruff,
  mypy, the OpenAPI contract and the web types) in one command, which is the same set CI runs on every push. The
  checks that need a key stay manual, and each one is recorded with `scripts/record_live_check.py`.
- **What no check here covers.** The scan check needs Semgrep and `bwrap` on the host as well as a key, and neither
  this host's test run nor CI supplies a key, so nothing in this repository has run a real scan with a real model.

## The connection budget, and the shared limiter

Two questions in [structure.md](architecture.md) section 3 were written down as prerequisites for a load test: the
connection pool budget, and whether the rate limiter and the idempotency cache survive a second API process. This is
the decision document for both, with the numbers. It changes no code.

### What is already shared

The limiter and the idempotency records are not per process. The buckets are a table (`rate_limit_buckets`, UNLOGGED,
migration 0006) spent with one atomic statement per check, and `api/app.py` wires `PostgresRateLimiter`. An
`Idempotency-Key` is a row in `idempotency_records`, serialised by a transaction-scoped advisory lock. So the premise
in structure.md 3.3 ("a second API instance doubles every bucket and can replay a mutation") was true when it was
written and is not true now.

What that sharing costs a request, measured by `backend/tests/test_shared_limit_cost.py`:

| What | Cost |
| --- | --- |
| one rate-limit check | 1 statement in its own transaction, 0.147 ms (mean of 200) |
| a check while the request holds a connection | 2 connections at peak, not 1 |
| `POST /v1/projects`, end to end | 7 statements: 1 bucket spend, 2 for the idempotency record, 1 advisory lock |

The second row is the one that matters for the budget: a limited request needs two connections at once, because the
limiter's transaction is separate from the request's on purpose (a rolled-back failed login still has to count).

### The pool as it actually is

As measured for this note, before the budget below was applied (it has landed since, in `make_engine`), `api/main.py`,
`worker/main.py` and `worker/purge.py` each built their engine with `create_engine(url,
pool_pre_ping=True)` and no pool arguments, so each took SQLAlchemy's defaults: `pool_size=5`, `max_overflow=10`,
`pool_timeout=30` seconds. That was **15 connections per process**, not the 5 + 5 that structure.md 3.2 states; the
5 + 5 lives in `infrastructure/database/session.py:make_engine`, which nothing in `src` calls.

`compose.yaml` sets no `max_connections`, so Postgres 16 uses its default of 100, three of them reserved for
superusers: 97 usable. The arithmetic:

| Processes | Connections at full saturation | Against 97 |
| --- | --- | --- |
| 1 API | 15 | fits |
| 1 API + 1 worker + 1 purge | 45 | fits |
| 6 | 90 | fits, barely |
| 7 | 105 | the seventh process's extra connections get "too many clients already" |

Inside one API process the pool is not the first limit: the routes are sync, so they run in anyio's thread pool of 40,
and up to 40 requests can be in flight. When the pool has no connection left, a request waits up to `pool_timeout` (30
seconds) and then fails as a 500 `internal_error`. A limited request can also hold two connections, so about seven
concurrent limited requests exhaust a process's 15.

### Two options

**A. Keep direct connections, write the budget down, and fail fast.**

- Set the pool explicitly in the three entrypoints: `pool_size=5, max_overflow=10` (15 per process, which is what
  they already reach by default, so nothing shrinks and the number is stated rather than implied).
- Cap long-lived processes at 8: 80 of the 97 usable connections.
- Set `pool_timeout` to 5 seconds and answer a pool timeout with `503 unavailable, retryable` instead of a 500 after
  30 seconds.

Cost: no new service, no new failure mode. The ceiling is a number in a config file and an operator rule, so it is
only as good as the deployment following it.

**B. Put pgbouncer in front, in transaction mode.**

- Postgres sees a fixed 20-40 server connections whatever the process count; each process keeps 5 + 10.
- Process count then grows until CPU, not connections, is the limit: ten API processes would be 100 client connections
  against 40 server ones.

Cost: one more service to run, configure and monitor, and psycopg3 must stop using server-side prepared statements
(`prepare_threshold=0`) or the pooler has to run in session mode, which gives back most of the benefit. The two things
this code relies on are both pooler-safe: the advisory lock is transaction-scoped, and the limiter's own transaction is
an ordinary one.

Under both options the limiter and the idempotency records stay in Postgres. At 0.147 ms and one statement per check,
a Redis bucket store would buy latency the database does not cost, and it would add a second place where a limit can
be lost. The connection is the part that binds, and that is the pool, not the limiter.

### Recommendation, and what is not decided

Take A now: it is a small change to three entrypoints and one error mapping, and the current numbers (one API process,
one worker, one purge: 45 of 97 connections) fit with room. Move to B when the process count passes 8, or when the
load test shows requests waiting for a connection.

The decision itself is not mine: it sets the deployment shape, and hosting is Phase 5 work placed there by the product
owner (ADR-018, O2-O4). These numbers are the input when that is decided; until then A is the reading that
needs no infrastructure nobody has agreed to run.

## What one status poll costs

The status route (`GET /v1/projects/{id}/scans/{scan_id}/status`) is the one endpoint whose load is set by people
rather than by scans: every open client polls it while a scan runs. It answers `coverage` from the same
digest-checked report body that `/report` and `/export` serve, so that it can never show a number no other route
would serve. The cost of that choice had been estimated in [structure.md](architecture.md) and never measured.

This note has the measurement. The decision it supports: keep the behaviour, and treat the numbers below as the
crossover to watch, not a reason to change the route today.

### What a poll does

Three reads, in this order (this is the poll as it was measured; the status route has since gained two more, see below):

1. `backend/src/tracex/modules/reviews/stages.py` `rows` — the stage rows of the run.
2. `SELECT 1 FROM reports WHERE run_id=… AND project_id=…` — whether a report exists at all (`report_available`).
3. `modules/reviews/report.py:load_report` — the stored body and its digest, then `sha256` over the whole body and
   `json.loads` of it, to read `coverage`.

The third is the one that scales with the report: the body is inline in `reports.payload_ref`, so the poll moves the
whole report out of Postgres and hashes and parses it on every request.

### How it was measured

`backend/tests/test_status_poll_cost.py` builds a completed run with 25, 400 and 1,600 findings, publishes a report
body shaped like the one the pipeline writes, and polls the route twenty times per size. It records the statements the
poll runs (`before_cursor_execute`), the size of every `sha256` input during a poll, and the median wall time of a
poll through the test client. The hash and the parse are also timed on their own, without HTTP, so the two costs can
be told apart. Times are from one development machine and are indicative; the byte counts are exact.

| findings | report body | statements per poll | bytes hashed per poll | poll, median | hash + parse |
| --- | --- | --- | --- | --- | --- |
| 25 | 24 KB | 6 | 24 KB | 3.0 ms | 0.07 ms |
| 400 | 346 KB | 6 | 346 KB | 3.9 ms | 1.02 ms |
| 1,600 | 1.38 MB | 6 | 1.38 MB | 9.3 ms | 4.08 ms |

**Update after the agent and activity reads (Phase 1.4).** The status route now also reads the run's specialist and reviewer
rows (`agents`) and its persisted model-unit activity (`activity`), two more statements, so a poll is 8 statements
where it was 6, and still the same at every report size. The 8 is the count reported when the same test was run on that
change, not a new measurement made for this note; what CI pins is that the count is equal at 25 and 1,600 findings and
within the cap of 10 in `backend/tests/test_status_poll_cost.py`. The two new reads are over small row sets and do not
touch the report body, so the bytes hashed per poll and the millisecond figures in the table above are unchanged in
kind but were measured before them and have not been re-run.

The poll hashes 43 bytes more than the body at every size: the request's own plumbing, not the report. The statement
count does not move with the report; the bytes moved per poll do, linearly.

### What the numbers say

The report work is a few percent of a poll on a small report and the largest single cost on a large one: 2 percent of
the poll at 24 KB, 26 percent at 346 KB, 44 percent at 1.38 MB.

At the load target in [structure.md](architecture.md) section 3 (50 status polls per second, one API instance), the same
numbers per second of steady state:

| report body | bytes read from Postgres | CPU spent hashing and parsing |
| --- | --- | --- |
| 24 KB | 1.2 MB/s | 3.6 ms/s (0.4 % of a core) |
| 346 KB | 17 MB/s | 51 ms/s (5 % of a core) |
| 1.38 MB | 69 MB/s | 204 ms/s (20 % of a core) |

So: affordable at the sizes a normal scan produces, and the first thing to break if reports get large, because it
scales with report size times poll rate rather than with anything the system can bound.

### The decision

Keep it as it is. The correctness property (status can never show coverage that `/report` would refuse) is worth 1 ms
on a 346 KB report, and a normal report is well under that. Nothing in the poll's shape needs to change to hit the
section 3 target at those sizes.

If the load test or production shows reports above roughly a megabyte per poll at the target rate, the fix is known
and small: `reports` gains a `coverage` column, written in the same publish transaction that writes the body and its
digest, and the status route reads that column instead of the body. `/report` and `/export` keep verifying the digest,
which is where the check protects a customer. That turns a poll from 1.38 MB and 4.1 ms of hashing into about a
kilobyte and nothing, and it is a change to one write and one read, not to the report contract. It is not built now,
because the measurement does not ask for it.

## Container image scan

Written 4 Dec 2026. What ran, what did not, and what the scan says today.

### What it does
`scripts/image_scan.sh` scans container images with Trivy and counts HIGH and CRITICAL findings that have a fix available
(`--ignore-unfixed`: a finding nobody can fix is not something this repository can act on). It prints one line per image, the
findings with the fixed version, and a table on the CI job summary. Trivy is the release `catalog/tools/trivy.json` pins, downloaded from the
project's GitHub release and refused unless its SHA-256 matches the one in the script. It is not taken from a marketplace
action. Accepted findings go in `.trivyignore` with an `exp:` date. Nothing is accepted today.

The `docker` job in CI builds the compose images and then runs the script with no arguments as a step of its own, so it scans the images the stack uses without building them a second time.

### Report-only, on purpose
The script exits 0 on findings and when a scan cannot run (no network for the advisory database, a registry outage). So
the job cannot turn the pipeline red for a reason the repository cannot fix, and it says "INCOMPLETE" when a scan did not run.
`TRACEX_IMAGE_SCAN_GATE=1` makes it a gate: exit 1 on any finding, exit 2 when a scan could not run.

It stays report-only until the base images are pinned and refreshed on a schedule. Turn the gate on when a scheduled
rebuild brings the count to zero, or each remaining finding is in `.trivyignore` with a reason and an expiry.

### What it says today
Measured on 4 Dec 2026 against the registry images the Dockerfiles started from that day, with Trivy 0.77.0 and its
advisory database of that day. The tags have moved since (the web build stage is `node:26-slim` and the web image is
`nginx:1.31-alpine`), so the numbers below are what those earlier tags scanned at, not what today's do. These are the base images only: the images CI builds also hold our code and Python packages, which this run did not scan.

| Base image | Used by | Fixable HIGH/CRITICAL | Critical |
|---|---|---|---|
| `python:3.12-slim` | API, migrate, maintenance, alerts, worker | 7 | 0 |
| `postgres:16.16` | database | 34 | 1 |
| `node:22-slim` (now `node:26-slim`, unmeasured) | web build stage only (not in the final image) | 37 | 1 |
| `nginx:1.30-alpine` (now `1.31-alpine`, unmeasured) | web | 13 | 0 |

- The python findings are `openssl`, `libssl3t64`, `libzstd1` and `openssl-provider-legacy`, fixed in Debian packages that the
  image has not picked up yet. A rebuild picks them up when the upstream image does.
- The nginx image was the outlier: `1.27-alpine` had 80 fixable findings (3 critical). `1.30-alpine` (nginx.org's stable
  line on 4 Dec 2026) scanned at 13 and 0 critical (mostly `libxml2`, fixed in a newer Alpine package). The Dockerfile has
  since moved to `1.31-alpine`, which nobody has scanned.
  The web image build was not run here (no Docker), so the CI `docker` job is the first real check of it.
- The postgres and node numbers are mostly OS libraries and the Go standard library of tools bundled in the image.

### What was and was not run
- Run: the pinned download and its checksum check (a wrong checksum is refused, exit 2), the scan of the four base images from a
  registry without Docker, the findings output, the Markdown summary, the gate exit codes (1 on findings, 2 when a scan could not
  run, 0 when report-only), and shellcheck on the script.
- Not run: a scan of the images this repository builds (there is no Docker on the authoring host), and the CI job itself. Its
  first real run is on the pull request.
- Not covered: secrets and Dockerfile misconfiguration scanning (`--scanners vuln` only), and anything that runs after build.
