#!/usr/bin/env sh
# Start the local stack without replacing an existing session secret.
set -eu
case "$#:${1:-}" in
  0:) ;;
  1:--help|1:-h) echo 'Usage: ./start.sh'; exit 0 ;;
  *) echo 'Usage: ./start.sh' >&2; exit 2 ;;
esac
CDPATH='' cd -P -- "$(dirname -- "$0")"
command -v docker >/dev/null 2>&1 || { echo 'Docker is missing from PATH.' >&2; exit 1; }
docker info >/dev/null 2>&1 || { echo 'Start Docker and try again.' >&2; exit 1; }
docker compose version >/dev/null 2>&1 || { echo 'Docker Compose v2 is required.' >&2; exit 1; }

if [ ! -e .env ] && [ ! -L .env ] && [ -z "${TRACEX_SESSION_SECRET:-}" ]; then
  # Hex avoids quoting and padding. Check the length even if an entropy read was short.
  secret=$(od -An -N 32 -tx1 /dev/urandom | tr -d '[:space:]')
  [ "${#secret}" -eq 64 ] || { echo 'Could not generate a session secret.' >&2; exit 1; }
  (umask 077; set -C; printf 'TRACEX_SESSION_SECRET=%s\n' "$secret" > .env)
  unset secret
  echo 'Created .env with a new session secret.'
fi
docker compose config --quiet
echo 'Building and starting TraceX. The first build may take several minutes.'
if ! docker compose up --build --detach --wait; then
  docker compose ps --all >&2 || true
  echo 'Start failed. Check docker compose logs.' >&2
  exit 1
fi
echo 'TraceX is up: http://localhost:8080  (API health: http://localhost:8080/v1/health)'
