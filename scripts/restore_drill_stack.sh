#!/usr/bin/env bash
# REQ-027: restore the compose stack's own data from a copy, on the machine that runs it.
#
#   scripts/restore_drill_stack.sh [http://localhost:8080]
#
# The smoke script (`scripts/backup_restore_smoke.sh`) restores a database from a dump and compares every table's row
# count; the drill (`backend/scripts/restore_drill.py`) proved it over a populated database on an embedded server. What
# neither did is run it on the stack: the compose file in this repository is what the owner runs, and this script runs
# the same comparison against it, after a review has been scanned through it, so the rows under test are the ones a
# customer would miss.
#
# It runs inside the `postgres` service, which carries `pg_dump`, `pg_restore` and `psql` at the server's own version,
# and it archives the `data` volume beside the dump, because uploads live there and not in the database.
set -euo pipefail

BASE="${1:-http://localhost:8080}"
BASE="${BASE%/}"
USER_NAME="${POSTGRES_USER:-tracex}"
PASSWORD="${POSTGRES_PASSWORD:-tracex}"
DATABASE="${POSTGRES_DB:-tracex}"
URL="postgresql://${USER_NAME}:${PASSWORD}@localhost:5432/${DATABASE}"

echo "stack: $(docker compose version --short) on $(docker info --format '{{.OperatingSystem}}' 2>/dev/null || echo unknown)"
docker compose ps --format '{{.Service}} {{.State}}'

# The rows this drill is about: a review that ran through the stack, its report and its evidence.
counts() {
  docker compose exec -T postgres psql "$URL" -qAt -c \
    "SELECT 'projects=' || (SELECT count(*) FROM projects)
          || ' scans=' || (SELECT count(*) FROM reviews)
          || ' findings=' || (SELECT count(*) FROM findings)
          || ' reports=' || (SELECT count(*) FROM reports)
          || ' exports=' || (SELECT count(*) FROM exports)"
}
echo "before: $(counts)"
BEFORE="$(counts)"
case "$BEFORE" in
  *"scans=0"*) echo "FAIL: the stack holds no review, so a restore would compare empty tables" >&2; exit 1;;
esac

# 1. The smoke script, inside the container that has the client tools.
docker compose cp scripts/backup_restore_smoke.sh postgres:/tmp/backup_restore_smoke.sh
docker compose exec -T postgres bash /tmp/backup_restore_smoke.sh "$URL"

# 2. The object store, which the database knows nothing about.
VOLUME="$(docker compose config --volumes | grep -x 'data')"
PROJECT="$(docker compose config --format json | python3 -c 'import json,sys; print(json.load(sys.stdin)["name"])')"
FULL="${PROJECT}_${VOLUME}"
FILES="$(docker run --rm -v "${FULL}:/data:ro" alpine sh -c 'find /data -type f | wc -l')"
work="$(mktemp -d)"
trap 'rm -f "$work/objects.tar"; rmdir "$work"' EXIT
docker run --rm -v "${FULL}:/data:ro" alpine tar -C /data -cf - . > "$work/objects.tar"
LISTED="$(tar -tf "$work/objects.tar" | awk '!/\/$/ { n++ } END {print n+0}')"
echo "objects: ${FILES} files in ${FULL}"
[ "$FILES" = "$LISTED" ] || { echo "FAIL: the archive lists ${LISTED} files, the volume holds ${FILES}" >&2; exit 1; }

# 3. The stack still answers after the dump, and the rows are still the ones it had.
AFTER="$(counts)"
[ "$BEFORE" = "$AFTER" ] || { echo "FAIL: the stack's rows changed during the drill: ${BEFORE} -> ${AFTER}" >&2; exit 1; }
curl -fsS --max-time 15 "${BASE}/v1/health/ready" >/dev/null
echo "OK: ${BEFORE}, ${FILES} object files archived and listed, readiness still green"
