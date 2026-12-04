#!/usr/bin/env bash
# Backup and restore smoke test (F5). Proves a backup can actually be restored, without touching the live database.
#
#   scripts/backup_restore_smoke.sh <admin-database-url> [object-store-dir]
#
# 1. pg_dump (custom format) of the database named in the URL, into a temp directory.
# 2. If an object store directory is given, a tar of it (uploads are stored outside the database).
# 3. Restore the dump into a new scratch database next to the original, never over it.
# 4. Compare the row count of every public table, original against restored. Any difference fails.
# 5. If a tar was made, list it and check the file count matches the directory.
# 6. Drop the scratch database and delete the temp directory, also on failure.
#
# Needs pg_dump, pg_restore and psql on PATH (use the version that matches the server). The URL must be a plain
# libpq URL (postgresql://user:pass@host:port/dbname), not the SQLAlchemy +psycopg form, and the user must be able
# to create databases. Row counts only: this does not prove the data is semantically right, only that it came back.
set -euo pipefail

url="${1:?usage: $0 <postgresql://user:pass@host:port/dbname> [object-store-dir]}"
objects="${2:-}"
case "$url" in postgresql://*|postgres://*) ;; *) echo "use a postgresql:// URL" >&2; exit 2;; esac
for tool in pg_dump pg_restore psql; do command -v "$tool" >/dev/null || { echo "$tool not found" >&2; exit 2; }; done

# Split the URL into "<prefix>/", the database name, and an optional "?query" (host=/socket/dir and the like).
query=""; [ "${url#*\?}" != "$url" ] && query="?${url#*\?}"
nq="${url%%\?*}"
prefix="${nq%/*}/"
src_db="${nq##*/}"
dburl() { printf '%s%s%s' "$prefix" "$1" "$query"; }
scratch="tracex_restore_$(date +%s)_$$"
work="$(mktemp -d)"
cleanup() { psql "$(dburl postgres)" -qAt -c "DROP DATABASE IF EXISTS \"$scratch\"" >/dev/null 2>&1 || true; rm -rf "$work"; }
trap cleanup EXIT

echo "dump $src_db"
pg_dump --format=custom --no-owner --file "$work/db.dump" "$url"
size=$(wc -c < "$work/db.dump")
[ "$size" -gt 0 ] || { echo "FAIL: empty dump" >&2; exit 1; }

if [ -n "$objects" ]; then
  [ -d "$objects" ] || { echo "FAIL: $objects is not a directory" >&2; exit 1; }
  tar -C "$objects" -cf "$work/objects.tar" .
fi

echo "restore into $scratch"
psql "$(dburl postgres)" -qAt -c "CREATE DATABASE \"$scratch\""
pg_restore --no-owner --exit-on-error --dbname "$(dburl "$scratch")" "$work/db.dump"

counts() {  # prints "table count" for every public table, sorted; names go through psql's identifier quoting
  local u="$1" t
  while IFS= read -r t; do
    printf '%s %s\n' "$t" "$(psql "$u" -qAt -v "t=$t" <<<'SELECT count(*) FROM :"t"')"
  done < <(psql "$u" -qAt -c "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY 1")
}
counts "$url" > "$work/before.txt"
counts "$(dburl "$scratch")" > "$work/after.txt"
tables=$(wc -l < "$work/before.txt")
[ "$tables" -gt 0 ] || { echo "FAIL: no tables found" >&2; exit 1; }
if ! diff -u "$work/before.txt" "$work/after.txt"; then echo "FAIL: restored row counts differ" >&2; exit 1; fi

if [ -n "$objects" ]; then
  want=$(find "$objects" -type f | wc -l)
  got=$(tar -tf "$work/objects.tar" | grep -vc '/$' || true)
  [ "$want" = "$got" ] || { echo "FAIL: object tar has $got files, directory has $want" >&2; exit 1; }
  echo "objects: $got files archived and listed"
fi
echo "OK: $tables tables restored with identical row counts (dump $size bytes)"
