#!/usr/bin/env sh
# Default shutdown preserves the named database and object-store volumes.
set -eu
case "$#:${1:-}" in
  0:|1:--delete-data) ;;
  1:--help|1:-h) echo 'Usage: ./stop.sh [--delete-data]'; exit 0 ;;
  *) echo 'Usage: ./stop.sh [--delete-data]' >&2; exit 2 ;;
esac
CDPATH='' cd -P -- "$(dirname -- "$0")"
command -v docker >/dev/null 2>&1 || { echo 'Docker is missing from PATH.' >&2; exit 1; }
docker compose version >/dev/null 2>&1 || { echo 'Docker Compose v2 is required.' >&2; exit 1; }
if [ "${1:-}" = "--delete-data" ]; then
  printf 'This permanently deletes the TraceX database and uploads. Type DELETE to continue: '
  if ! IFS= read -r answer || [ "$answer" != DELETE ]; then
    echo 'Cancelled. Data kept.' >&2
    exit 1
  fi
  docker compose down --volumes --remove-orphans
  echo 'Stopped. Containers, network and data volumes removed.'
else
  docker compose down --remove-orphans
  echo 'Stopped. Containers and network removed. Data volumes kept.'
fi
