#!/usr/bin/env sh
# Shell version of stop.ps1. ./stop.sh keeps data; ./stop.sh --delete-data asks for DELETE and removes volumes too.
set -eu
cd "$(dirname "$0")"
if [ "${1:-}" = "--delete-data" ]; then
  printf 'This permanently deletes the TraceX database and uploaded data. Type DELETE to continue: '
  read -r answer
  [ "$answer" = "DELETE" ] || { echo "Cancelled. Nothing was changed."; exit 1; }
  docker compose down --volumes --remove-orphans
  echo "Stopped. Containers, network and data volumes removed."
else
  docker compose down --remove-orphans
  echo "Stopped. Containers and network removed. Data volumes kept."
fi
