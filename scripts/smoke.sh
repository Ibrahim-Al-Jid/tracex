#!/usr/bin/env bash
# HTTP smoke test for a running stack (local compose, or staging after a deploy). F6.
#
#   scripts/smoke.sh <base-url>        e.g. http://localhost:8080 or https://staging.example.test
#
# Checks, in order: liveness, readiness, the contract document, the security headers, that a well-formed request id is returned,
# that a malformed incoming id is replaced, that an unauthenticated account route is 401, and that a cross-origin
# register is refused. It creates no account and sends no credentials. Exit 0 only if every check passes.
set -uo pipefail
base="${1:?usage: $0 <base-url>}"; base="${base%/}"
fail=0
check() {  # name, expected, actual
  if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1: expected $2, got $3"; fail=1; fi
}
code() { curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }

check "live" 200 "$(code "$base/v1/health/live")"
check "ready" 200 "$(code "$base/v1/health/ready")"
check "legacy health" 200 "$(code "$base/v1/health")"
check "openapi document" 200 "$(code "$base/v1/openapi.json")"
check "unauthenticated route" 401 "$(code "$base/v1/projects")"
check "foreign origin refused" 403 "$(code -X POST "$base/auth/register" -H 'Origin: https://evil.example.test' \
  -H 'Content-Type: application/json' -d '{"email":"smoke@example.test","password":"not used, refused first"}')"

hdrs="$(curl -s -D - -o /dev/null --max-time 10 -H 'X-Request-Id: smoke-0123456789abcdef' "$base/v1/health/live")"
# Straight to the API the id is echoed; through the web proxy nginx sets its own, so accept any well-formed id.
rid="$(echo "$hdrs" | tr -d '\r' | awk -F': ' 'tolower($1)=="x-request-id"{print $2}')"
[[ "$rid" =~ ^[A-Za-z0-9_.-]{8,64}$ ]] && echo "ok   request id present" || { echo "FAIL request id present"; fail=1; }
echo "$hdrs" | grep -qi '^x-content-type-options: nosniff' && echo "ok   nosniff" || { echo "FAIL nosniff"; fail=1; }
echo "$hdrs" | grep -qi '^x-frame-options: deny' && echo "ok   frame deny" || { echo "FAIL frame deny"; fail=1; }
echo "$hdrs" | grep -qi '^cache-control: no-store' && echo "ok   no-store" || { echo "FAIL no-store"; fail=1; }
bad="$(curl -s -D - -o /dev/null --max-time 10 -H 'X-Request-Id: x' "$base/v1/health/live" | tr -d '\r' | awk -F': ' 'tolower($1)=="x-request-id"{print $2}')"
[ "$bad" != "x" ] && [ -n "$bad" ] && echo "ok   malformed request id replaced" || { echo "FAIL malformed request id replaced"; fail=1; }

[ "$fail" = 0 ] && echo "SMOKE OK: $base" || { echo "SMOKE FAILED: $base"; exit 1; }
