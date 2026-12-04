# Operations runbook (F2)

Written 4 Dec 2026. Everything here was run on a Linux host against a local API and PostgreSQL unless it says otherwise.

## Probes
- `GET /v1/health/live`: the process answers. Never touches the database, so a database outage does not look like a dead API.
- `GET /v1/health/ready`: 200 when the database answers `SELECT 1`, 503 `{"status":"not_ready"}` otherwise. Use this for load balancer and deploy gates.
- `GET /v1/health`: same as live. Kept for existing probes (the compose healthcheck).

## Correlation ids
- nginx sets `X-Request-Id` on every proxied request. The API keeps an incoming id that matches `[A-Za-z0-9_.-]{8,64}` and replaces anything else, then returns it in the response header, the error body, every log line and every audit row for that request.
- The worker has no inbound request. It sets `job-<job id>` for the whole job, so one job's log lines share one id. The request that created a job stores its id in `jobs.request_id` (migration 0021, nullable; jobs created before it, and jobs created outside a request, have none). The worker logs one `job claimed` line carrying it, and the `queue_age` alert names it, so a stuck job leads back to the request that made it.

## Alerts
`python -m tracex.worker.alerts` prints one JSON line per firing alert and exits 1 if any fire. Run it from a scheduler every minute and page on a non-zero exit.
- `queue_age`: the oldest queued job is older than `queue_age_alert_seconds` (300).
- `worker_heartbeat`: a leased job has no heartbeat for longer than `heartbeat_stale_seconds` (60).
Both read the `jobs` table, so they fire even when the worker is the thing that is down.

The compose file runs it as the `alerts` service (`python -m tracex.worker.alerts --watch`). It checks every `alert_interval_seconds` (60). It prints one JSON line when an alert starts firing, again every `alert_repeat_seconds` (900) while it keeps firing, and when it clears, so a stuck queue is one line and not one per minute. A check that fails (for example the database is down) is logged and retried; it does not stop the service.
- **Chosen path: the container log** (`docker compose logs alerts`). It costs nothing and always works, but nobody is paged by it. Whoever runs the stack must watch it or forward it.
- **Optional webhook:** set `TRACEX_ALERT_WEBHOOK_URL` and each event is also posted there as JSON. It must be `https`, or `http` to localhost. The URL is treated as a secret (it often carries a token) and is never logged; a failed post is logged without it.
- **No pager is chosen.** A paid pager is a product-owner decision and nothing was assumed. The one-shot form (`python -m tracex.worker.alerts`, exit 1 when anything fires) still works from any external scheduler.
- Tested without Docker: the watch loop, repeat and clear behaviour, the webhook against a local receiver, and a dead database. Not tested: the `alerts` compose service starting in a real stack.

## Metrics
In-process only (`tracex.infrastructure.observability.metrics`): `http_request_seconds{method,status_class}`, `job_queue_age_seconds`, `job_duration_seconds{outcome}`, each with count, sum, p50 and p95 over the last 1000 samples. There is no scrape endpoint and no exporter, so nothing leaves the process yet. Not measured yet: per-stage timing, provider wait, analyzer time, tokens and cost, cache hits.

## Operating stats
`python -m tracex.worker.stats` prints one JSON report from `stage_runs`, `resource_usage`, `model_usage` and `jobs`: stage timing, resource and model use, and job outcomes. It only reads. Run it on demand or from the same scheduler as the alerts. It reports what the tables hold; cache hits are not recorded anywhere yet, so they are not in the report.

## Smoke test
`scripts/smoke.sh <base-url>` runs 11 checks and creates nothing. The request id check accepts any well-formed id, because the web proxy sets its own; a server that echoes a malformed id still fails. The script was reviewed with shellcheck and run against a stand-in server in four modes (echoing, proxy-style, echoing everything, no id); it has not run against the real nginx here. CI runs it in the `docker` job against `http://localhost:8080`. For staging: `scripts/smoke.sh https://<staging host>` after each deploy; a deploy is not accepted until it prints `SMOKE OK`.

## Backup and restore
`scripts/backup_restore_smoke.sh 'postgresql://user:pass@host:5432/tracex' /data/objects` dumps the database, restores it into a scratch database beside it, compares the row count of every public table and checks the object archive, then drops the scratch database. It never writes to the live database. Use the `pg_dump` that matches the server's major version (a mismatch is refused by pg_dump). It handles table names with spaces (an earlier version split them on spaces and failed). Row counts are only stable on a quiet database: a busy one can differ between the dump and the check. CI now runs it in `migration-rollback` against the migrated schema (an empty database, so it proves the mechanics and the schema, not production data); that step's first run is on a PR. Row counts show that data came back, not that it is correct. `backup_retention_days` (30) is still declared but not enforced; nothing creates or prunes backups on a schedule.

## Container image scan
`scripts/image_scan.sh` (pinned Trivy, checksum-verified) lists fixable HIGH and CRITICAL findings in the four images the stack uses. The CI `image-scan` job runs it in report mode and shows the table in the job summary. It does not block a merge until `TRACEX_IMAGE_SCAN_GATE=1` is set. See `image-scan.md`. At the first local run the base images had fixable findings (python:3.12-slim 7, postgres:16 34, node:22-slim 37, nginx:1.27-alpine 80). The web image moved to nginx:1.30-alpine, which scans at 13 with none critical.

## CI file checks
`python scripts/lint_ci_files.py` parses the workflow and compose file, rejects repeated keys and runs `bash -n` on every `run:` block. CI runs it with shellcheck first, because an invalid workflow file means no job runs at all.

## Staging (not done, last step)
Hosting is the last step of the sequence (see the Blueprint, delivery, "Sequence change"). Blocked on the hosting decision (ADR-018, a cost number from the product owner). Nothing paid is started. When approved: deploy the compose stack, set `TRACEX_COOKIE_SECURE=true`, `TRACEX_ENVIRONMENT` to anything but `development`, a real SMTP relay, `TRACEX_ALLOWED_ORIGINS` to the staging origin, `TRACEX_TRUSTED_PROXIES` to the real proxy network, then run the smoke test and the backup smoke.
