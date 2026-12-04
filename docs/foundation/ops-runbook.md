# Operations runbook (F2)

Written 4 Dec 2026. Everything here was run on a Linux host against a local API and PostgreSQL unless it says otherwise.

## Probes
- `GET /v1/health/live`: the process answers. Never touches the database, so a database outage does not look like a dead API.
- `GET /v1/health/ready`: 200 when the database answers `SELECT 1`, 503 `{"status":"not_ready"}` otherwise. Use this for load balancer and deploy gates.
- `GET /v1/health`: same as live. Kept for existing probes (the compose healthcheck).

## Correlation ids
- nginx sets `X-Request-Id` on every proxied request. The API keeps an incoming id that matches `[A-Za-z0-9_.-]{8,64}` and replaces anything else, then returns it in the response header, the error body, every log line and every audit row for that request.
- The worker has no inbound request. It sets `job-<job id>` for the whole job, so one job's log lines share one id. Linking an API request id to the job it created needs a column on `jobs` (a migration) and is not built.

## Alerts
`python -m tracex.worker.alerts` prints one JSON line per firing alert and exits 1 if any fire. Run it from a scheduler every minute and page on a non-zero exit.
- `queue_age`: the oldest queued job is older than `queue_age_alert_seconds` (300).
- `worker_heartbeat`: a leased job has no heartbeat for longer than `heartbeat_stale_seconds` (60).
Both read the `jobs` table, so they fire even when the worker is the thing that is down. Nothing schedules this yet; the compose file has no alert service and no pager is chosen.

## Metrics
In-process only (`tracex.infrastructure.observability.metrics`): `http_request_seconds{method,status_class}`, `job_queue_age_seconds`, `job_duration_seconds{outcome}`, each with count, sum, p50 and p95 over the last 1000 samples. There is no scrape endpoint and no exporter, so nothing leaves the process yet. Not measured yet: per-stage timing, provider wait, analyzer time, tokens and cost, cache hits.

## Operating stats
`python -m tracex.worker.stats` prints one JSON report from `stage_runs`, `resource_usage`, `model_usage` and `jobs`: stage timing, resource and model use, and job outcomes. It only reads. Run it on demand or from the same scheduler as the alerts. It reports what the tables hold; cache hits are not recorded anywhere yet, so they are not in the report.

## Smoke test
`scripts/smoke.sh <base-url>` runs 11 checks and creates nothing. CI runs it in the `docker` job against `http://localhost:8080`. For staging: `scripts/smoke.sh https://<staging host>` after each deploy; a deploy is not accepted until it prints `SMOKE OK`.

## Backup and restore
`scripts/backup_restore_smoke.sh 'postgresql://user:pass@host:5432/tracex' /data/objects` dumps the database, restores it into a scratch database beside it, compares the row count of every public table and checks the object archive, then drops the scratch database. It never writes to the live database. Use the `pg_dump` that matches the server's major version (a mismatch is refused by pg_dump). Row counts show that data came back, not that it is correct. `backup_retention_days` (30) is still declared but not enforced; nothing creates or prunes backups on a schedule.

## Staging (not done)
Blocked on the hosting decision (ADR-018, a cost number from the product owner). Nothing paid is started. When approved: deploy the compose stack, set `TRACEX_COOKIE_SECURE=true`, `TRACEX_ENVIRONMENT` to anything but `development`, a real SMTP relay, `TRACEX_ALLOWED_ORIGINS` to the staging origin, `TRACEX_TRUSTED_PROXIES` to the real proxy network, then run the smoke test and the backup smoke.
