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

## Verified without a Docker daemon
- `compose.yaml` parses (YAML) and `docker compose config -q` runs in CI.
- Every environment name in compose is a real setting (`TRACEX_DATABASE_URL`, `TRACEX_SESSION_SECRET`, `TRACEX_OBJECT_STORE_DIR`, `TRACEX_SECRET_STORE_DIR`, `TRACEX_COOKIE_SECURE`, `TRACEX_ALLOWED_ORIGINS`) and the entrypoint `tracex.api.main:create` and `/v1/health` exist and are covered by the API test suite.
- The Python lock file installs in CI; migrations run against real PostgreSQL in tests; the web build passes in CI and locally.
- `.dockerignore` keeps the 2.9 GB benchmark sources and node_modules out of the build context.

## NOT verified (nobody has run these)
- `docker compose build` for the API image and the web image (Dockerfile steps, nginx config, `npm ci` inside the image).
- `docker compose up`: PostgreSQL health, the `migrate` one-shot, API start through uvicorn, API healthcheck, nginx proxy to `api:8000`, the browser flow through http://localhost:8080 including the Origin check (allowed origin is `http://localhost:8080`).
- `start.ps1` and `stop.ps1` themselves (never executed; PowerShell was not available on the build host).
- Volume ownership: the API runs as uid 10001 and writes `/data`; a named volume takes ownership from the image on first create, which has not been observed.

## To verify (needs a Docker host with compose v2)
1. `docker compose build` 2. `.\start.ps1` and confirm `docker compose ps` shows postgres, api and web healthy and migrate exited 0
3. open http://localhost:8080, register, sign in, create a project 4. `.\stop.ps1`, then `.\start.ps1` again: the project is still there
5. `.\stop.ps1 -DeleteData` and confirm `docker volume ls` shows no tracex volumes.
A CI job that runs steps 1 to 2 and curls `/v1/health` would verify the stack without the user; it was not added because the CI file is edited only by hand through the web editor.

## Not in the stack
The worker. The sandbox needs bubblewrap with unprivileged user namespaces on the host, or a rootless OCI runner that is not built. Without it no review runs through Docker.
