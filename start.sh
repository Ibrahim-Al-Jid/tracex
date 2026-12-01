#!/usr/bin/env sh
# Shell version of start.ps1 (macOS, Linux, WSL, Git Bash). Same behaviour: creates .env once, keeps data.
set -eu
cd "$(dirname "$0")"
command -v docker >/dev/null 2>&1 || { echo "Docker is not installed." >&2; exit 1; }
docker info >/dev/null 2>&1 || { echo "Docker is not running." >&2; exit 1; }
if [ ! -f .env ]; then
  printf 'TRACEX_SESSION_SECRET=%s\n' "$(head -c 48 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 48)" > .env
  echo "Created .env with a new session secret."
fi
docker compose up --build --detach --wait
echo "TraceX is up: http://localhost:8080  (API health: http://localhost:8080/v1/health)"
