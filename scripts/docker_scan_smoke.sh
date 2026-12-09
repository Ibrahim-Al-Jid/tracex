#!/usr/bin/env bash
# Run one real scan through a running stack and check the report. Proves the worker is up, can start its sandbox
# and writes a finding. Creates one account, one project and one scan; it never deletes anything.
#
#   scripts/docker_scan_smoke.sh <base-url>        e.g. http://localhost:8080
#
# The archive is the committed positive fixture (catalog/checks/CAP-WK-001-express-session/fixtures/positive), which must yield WK-001.
# Exit 0 only if the scan completes and the report holds that finding. Needs curl, python3 and jq.
set -euo pipefail
base="${1:?usage: $0 <base-url>}"; base="${base%/}"
here="$(cd "$(dirname "$0")/.." && pwd)"
fixture="$here/catalog/checks/CAP-WK-001-express-session/fixtures/positive"
for t in curl python3 jq; do command -v "$t" >/dev/null || { echo "$t not found" >&2; exit 2; }; done
[ -d "$fixture" ] || { echo "fixture not found: $fixture" >&2; exit 2; }
work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT
jar="$work/jar"; origin="${ORIGIN:-$base}"
email="scan-smoke-$(date +%s)-$$@example.test"; password="a long enough password"

python3 - "$fixture" "$work/fixture.zip" <<'PY'
import sys, zipfile, pathlib
src, out = pathlib.Path(sys.argv[1]), sys.argv[2]
with zipfile.ZipFile(out, "w") as z:
    for f in sorted(p for p in src.rglob("*") if p.is_file()):
        z.writestr(f.relative_to(src).as_posix(), f.read_bytes())
PY
size=$(wc -c < "$work/fixture.zip")
digest=$(python3 -c "import hashlib,sys;print(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest())" "$work/fixture.zip")

api() {  # method path [curl args...]; prints the body, fails on HTTP >= 400
  local m="$1" p="$2"; shift 2
  curl -fsS --max-time 60 -X "$m" -b "$jar" -c "$jar" -H "Origin: $origin" ${csrf:+-H "X-CSRF-Token: $csrf"} "$@" "$base$p"
}
csrf=""
api POST /auth/register -H 'Content-Type: application/json' -d "{\"email\":\"$email\",\"password\":\"$password\"}" >/dev/null
api POST /auth/login -H 'Content-Type: application/json' -d "{\"email\":\"$email\",\"password\":\"$password\"}" >/dev/null
csrf="$(api GET /v1/session | jq -r .csrf_token)"
if [ -z "$csrf" ] || [ "$csrf" = null ]; then echo "FAIL: no csrf token" >&2; exit 1; fi
key() { printf 'smoke-%s-%s' "$1" "$$$(date +%s)"; }

pid="$(api POST /v1/projects -H 'Content-Type: application/json' -H "Idempotency-Key: $(key proj)" -d '{"name":"scan smoke"}' | jq -r .id)"
aid="$(api POST "/v1/projects/$pid/assets" -H 'Content-Type: application/json' -d '{"identifier":"fixture"}' | jq -r .id)"
intent="$(api POST "/v1/projects/$pid/upload-intents" -H 'Content-Type: application/json' -H "Idempotency-Key: $(key intent)" \
  -d "{\"asset_id\":\"$aid\",\"expected_size\":$size,\"expected_digest\":\"$digest\"}")"
iid="$(jq -r .id <<<"$intent")"; url="$(jq -r .upload_url <<<"$intent")"
api PUT "$url" -H 'Content-Type: application/octet-stream' -H "Idempotency-Key: $(key put)" --data-binary "@$work/fixture.zip" >/dev/null
api POST "/v1/projects/$pid/artifacts/finalize" -H 'Content-Type: application/json' -H "Idempotency-Key: $(key fin)" -d "{\"intent_id\":\"$iid\"}" >/dev/null
sid="$(api POST "/v1/projects/$pid/scans" -H 'Content-Type: application/json' -H "Idempotency-Key: $(key scan)" -d "{\"asset_id\":\"$aid\"}" | jq -r .scan_id)"
echo "scan $sid queued"

deadline=$(( $(date +%s) + ${SCAN_TIMEOUT_SECONDS:-240} )); state=queued
while [ "$(date +%s)" -lt "$deadline" ]; do
  state="$(api GET "/v1/projects/$pid/scans/$sid/status" | jq -r .state)"
  case "$state" in completed|failed|cancelled) break;; esac
  sleep 3
done
echo "scan state: $state"
[ "$state" = completed ] || { echo "FAIL: scan did not complete (a scan that stays queued means no worker is running)" >&2; exit 1; }
# This checks the wiring - the image builds, the scan runs inside it, a finding comes back - and the unit tests own
# precision, so it asks which weakness the scan reported, not how many times: the check's positive fixture holds more
# than one file that misses the same rule, and it may gain another. The count is deliberately not pinned.
found="$(api GET "/v1/projects/$pid/scans/$sid/report" | jq -r '[.findings[].weakness_id] | unique | join(",")')"
[ -n "$found" ] || { echo "FAIL: the scan completed and reported no findings" >&2; exit 1; }
[ "$found" = "WK-001" ] || { echo "FAIL: expected only WK-001, got '$found'" >&2; exit 1; }
echo "SCAN SMOKE OK: completed with $found"
