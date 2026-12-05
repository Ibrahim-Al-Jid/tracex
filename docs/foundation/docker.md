# Docker: what is verified and what is not 

## Run (PowerShell on Windows, Docker Desktop running)
```powershell
.\start.ps1                 # builds, starts, waits until healthy. Opens nothing; browse to http://localhost:8080
.\stop.ps1                  # containers and network removed, database and uploads KEPT
.\stop.ps1 -DeleteData      # also deletes database and uploads, after you type DELETE
docker compose logs api     # when something fails
```
`start.sh` and `stop.sh` are the same scripts for macOS, Linux, WSL and Git Bash (`./stop.sh --delete-data`).
`start.ps1` creates `.env` with a random `TRACEX_SESSION_SECRET` once and never overwrites it.

## Trusted proxy network
The API believes `X-Forwarded-For` only from the proxies named in `TRACEX_TRUSTED_PROXIES`, and `compose.yaml` names the `edge` network (172.30.0.0/24) that only the web container reaches the API from. That is what keeps rate-limit buckets per client instead of per proxy: with nothing trusted the API keys every login on nginx's own address, so one bucket would be shared by every client, and with everything trusted any client could pick its own bucket. A deployment outside this compose file has to set the same variable to its own proxy network, and leaving it empty is safe but coarse.

## Verified in CI (Linux runner)
The `docker` job in `.github/workflows/ci.yml` exercises the stack end to end on every pull request and push:

1. `docker compose build` for the API image and the web image (Dockerfile steps, the Python install from the lockfile, `npm ci` and the web build inside the image, the nginx config).
2. `docker compose up --detach --wait`: PostgreSQL healthy, the `migrate` one-shot exits 0, the API starts under uvicorn and passes its healthcheck, nginx serves the web app.
3. Over HTTP through the web container at `http://localhost:8080`, with `Origin: http://localhost:8080`: `GET /v1/health`, register, log in with a cookie jar, then `GET /v1/session` with the cookie. That covers the Origin check, the session cookie and the nginx proxy to `api:8000`.
4. `docker compose down --remove-orphans`, then `up --detach --wait` again and log in again: the account survived, so stopping does not lose the database volume.
5. `docker compose down --volumes --remove-orphans` at the end, and on failure the job prints `docker compose ps -a` and the last 200 log lines.

Status: the job runs on every pull request and every push to main, so its current result is the `docker` check in the Actions tab, not a figure written here. It first passed on 1 Dec 2026 after one real failure (described below).

The defect it caught: the API Dockerfile copied a `policies/` directory that existed only as empty folders on the authoring host and was never committed, so the image build failed with `"/policies": not found`. Nothing reads that directory; the copy was removed and the build passed.

## NOT verified
- The worker image and service were not run by their author (no Docker host). The `docker` CI job builds the image, starts the service and runs `scripts/docker_scan_smoke.sh`; it passed on the Linux runner after the healthcheck was fixed (the sandbox in it had no `/lib64`). Nothing has run it on Windows, macOS or a production host.
- `start.ps1` and `stop.ps1` on Windows: never executed. PowerShell is not available on the authoring host or on the CI runner, so the Windows behaviour of those two scripts is unverified.
- `start.sh` and `stop.sh` themselves: the CI job runs the same `docker compose` commands, not the scripts.
- The `api` and `maintenance` services share the `data` volume. On a first create, the image's pre-made `/data/objects` and `/data/secrets` were copied into the volume by both containers at once and one failed with "mkdir ... secrets: file exists" (CI run 47296657909 on `f73789f`). The image now ships an empty `/data` owned by the service user, the stores create `objects` and `secrets` themselves, and `maintenance` waits for a healthy `api`. The `docker` CI job now cold-starts the stack three times on a fresh volume before the smoke test. Not run on a Docker host from here: the fix is checked only by `docker compose config` in CI and by that job.
- Volume ownership when the named volume already exists with different ownership (first create is covered by the CI run).

## The worker
`worker` is in the stack (`backend/Dockerfile.worker`): the API's Python install plus bubblewrap, Semgrep 1.187.0 in `/opt/sg`, OSV-Scanner v2.7.1 (sha256 checked at build) and the pinned advisory snapshot. It claims scan jobs and runs the analysers in bubblewrap, so a scan started in the web app now finishes through Docker. Before this the stack had no worker and every scan stayed queued.

What it costs in isolation. bubblewrap has to create user, mount and PID namespaces and mount `/proc`. Docker's default seccomp profile, AppArmor profile and masked `/proc` paths forbid that, so the `worker` service (only it) sets `seccomp=unconfined`, `apparmor=unconfined` and `systempaths=unconfined`. It is not privileged and has no added capabilities. The analysers still run inside bubblewrap's own namespaces with no network, but the container around the worker is weaker than Docker's default. A custom seccomp profile that allows only the namespace calls would narrow this; it is not written. Run this stack on a development machine, not on a shared host, until it is.

The worker's healthcheck starts the same bubblewrap sandbox. A host that cannot (user namespaces disabled, or Ubuntu 24.04's `kernel.apparmor_restrict_unprivileged_userns=1`, which the CI job turns off) shows the worker as unhealthy and `up --wait` fails, instead of scans that never finish.

`scripts/docker_scan_smoke.sh http://localhost:8080` registers an account, uploads the positive fixture, starts a scan, waits for it and checks the report holds WK-001. It fails when no worker runs. The `docker` CI job runs it.

The `maintenance` service is in the stack and needs nothing from the host: one `python -m tracex.worker.maintenance`
pass every `TRACEX_MAINTENANCE_INTERVAL_SECONDS` (900 by default), which purges projects whose restore window has
closed, expires abandoned upload intents and deletes Idempotency-Key records past their retention (ADR-034). The
service is built and started with the rest of the stack by the `docker` CI job on every pull request (`docker compose build`, then `up --detach --wait`). That job does not check what a maintenance pass deletes.
