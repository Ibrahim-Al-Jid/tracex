#!/usr/bin/env bash
# HTTP smoke test for a running stack (local compose, or staging after a deploy). F6.
#
#   scripts/smoke.sh <base-url>        e.g. http://localhost:8080 or https://staging.example.test
#
# Checks, in order: liveness, readiness, the legacy health route, the contract document, that an unauthenticated account
# route is 401, that a cross-origin register is refused, that a well-formed request id is returned, that the three security
# headers are set, and that a malformed incoming id is replaced. It creates no account and sends no credentials, and its
# last line says how many checks it ran, so a page quoting a count has the run to check it against. Exit 0 only if every
# check passes.
set -uo pipefail
base="${1:?usage: $0 <base-url>}"; base="${base%/}"
fail=0 ran=0 failed=0
check() {  # name, expected, actual
  ran=$((ran + 1))
  if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1: expected $2, got $3"; fail=1; failed=$((failed + 1)); fi
}
code() { curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }

check "live" 200 "$(code "$base/v1/health/live")"
check "ready" 200 "$(code "$base/v1/health/ready")"
check "legacy health" 200 "$(code "$base/v1/health")"
check "openapi document" 200 "$(code "$base/v1/openapi.json")"
check "unauthenticated route" 401 "$(code "$base/v1/projects")"
check "foreign origin refused" 403 "$(code -X POST "$base/auth/register" -H 'Origin: https://evil.example.test' \
  -H 'Content-Type: application/json' -d '{"email":"smoke@example.test","password":"not used, refused first"}')"

hdr() {  # headers of a GET to the liveness route, with an optional X-Request-Id; CRs removed
  curl -s -D - -o /dev/null --max-time 10 ${1:+-H "X-Request-Id: $1"} "$base/v1/health/live" | tr -d '\r'
}
rid_of() { awk -F': ' 'tolower($1)=="x-request-id"{print $2}'; }
pass() { ran=$((ran + 1)); echo "ok   $1"; }
flunk() { ran=$((ran + 1)); failed=$((failed + 1)); echo "FAIL $1"; fail=1; }
has() {  # name, pattern: the headers seen above carry a line matching the pattern (case-insensitive)
  if grep -qi "$2" <<<"$hdrs"; then pass "$1"; else flunk "$1"; fi
}

hdrs="$(hdr smoke-0123456789abcdef)"
# Straight to the API the id is echoed; through the web proxy nginx sets its own, so accept any well-formed id.
rid="$(rid_of <<<"$hdrs")"
if [[ "$rid" =~ ^[A-Za-z0-9_.-]{8,64}$ ]]; then pass "request id present"; else flunk "request id present"; fi
has nosniff '^x-content-type-options: nosniff'
has "frame deny" '^x-frame-options: deny'
has no-store '^cache-control: no-store'
if [ "${SMOKE_WEB:-0}" = 1 ]; then
  for page in / /index.html /login; do
    hdrs="$(curl -fsS --max-time 10 -D - -o /dev/null "$base$page" | tr -d '\r')"
    has "$page CSP" "^content-security-policy: .*frame-ancestors 'none'"
    has "$page frame" '^x-frame-options: deny$'
    has "$page referrer" '^referrer-policy: no-referrer$'
    has "$page nosniff" '^x-content-type-options: nosniff$'
    has "$page cache" '^cache-control: no-cache$'
  done
  asset="$(curl -fsS --max-time 10 "$base/" | grep -oE '/assets/[A-Za-z0-9._-]+\.(js|css)' | sed -n '1p')"
  if [ -n "$asset" ]; then
    check "static bundle" 200 "$(code "$base$asset")"
    hdrs="$(curl -fsS --max-time 10 -D - -o /dev/null "$base$asset" | tr -d '\r')"
    has "bundle nosniff" '^x-content-type-options: nosniff$'
    if grep -qi '^cache-control: no-cache' <<<"$hdrs"; then flunk "bundle cache"; else pass "bundle cache"; fi
  else
    flunk "SPA bundle reference"
  fi
fi
bad="$(hdr x | rid_of)"
if [ "$bad" != "x" ] && [ -n "$bad" ]; then pass "malformed request id replaced"; else flunk "malformed request id replaced"; fi

if [ "$fail" = 0 ]; then echo "SMOKE OK: $base ($ran checks)"; else echo "SMOKE FAILED: $base ($failed of $ran checks failed)"; exit 1; fi
