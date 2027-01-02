// Shared settings for the load-test scenarios. The seed script (seed.py) prints everything a scenario needs, and the
// scenarios read it from the environment: BASE_URL, ORIGIN, SESSION_COOKIE, CSRF_TOKEN, PROJECT_ID, ASSET_ID, SCAN_ID.
import http from 'k6/http';

// Unexpected errors, including an unreadable response, fail the write threshold.
export function quotaRefusal(response) {
  if (response.status !== 429) return false;
  try {
    return response.json("code") === "quota_exceeded";
  } catch {
    return false;
  }
}

export const BASE = __ENV.BASE_URL || 'http://localhost:8080';
// The API checks Origin on every mutation against the configured allowlist, and the value it knows is the web origin,
// not the API's own address. Compose sets TRACEX_ALLOWED_ORIGINS to http://localhost:8080.
export const ORIGIN = __ENV.ORIGIN || 'http://localhost:8080';
const COOKIE_NAME = 'tx_session';

export const PROJECT = __ENV.PROJECT_ID;
export const ASSET = __ENV.ASSET_ID;
export const SCAN = __ENV.SCAN_ID;

export function headers(extra) {
  return Object.assign({ 'Origin': ORIGIN, 'Cookie': COOKIE_NAME + '=' + __ENV.SESSION_COOKIE }, extra || {});
}

export function jsonHeaders(extra) {
  return headers(Object.assign({ 'Content-Type': 'application/json', 'X-CSRF-Token': __ENV.CSRF_TOKEN }, extra || {}));
}

// Any mutation needs the CSRF token, including the one whose body is the file itself.
export function writeHeaders(extra) {
  return headers(Object.assign({ 'X-CSRF-Token': __ENV.CSRF_TOKEN }, extra || {}));
}

// A mutation needs an Idempotency-Key of 8 to 128 characters, unique per attempt: the same key twice is a replay, not a
// second write, and a write scenario that replayed would measure the wrong path.
export function idempotencyKey(label) {
  return label + '-' + __VU + '-' + __ITER + '-' + Date.now();
}

export const API = {
  status: (pid, scan) => `${BASE}/v1/projects/${pid}/scans/${scan}/status`,
  report: (pid, scan) => `${BASE}/v1/projects/${pid}/scans/${scan}/report`,
  createScan: (pid) => `${BASE}/v1/projects/${pid}/scans`,
  cancel: (pid, scan) => `${BASE}/v1/projects/${pid}/scans/${scan}/cancel`,
  uploadIntent: (pid) => `${BASE}/v1/projects/${pid}/upload-intents`,
  finalize: (pid) => `${BASE}/v1/projects/${pid}/artifacts/finalize`,
};

export function absolute(url) {
  return url.startsWith('http') ? url : BASE + url;
}

export { http };

// SMOKE=1 keeps the shape of a run and shrinks the clock, so a script can be checked end to end in half a minute
// before an eleven-minute run is started.
export const SMOKE = __ENV.SMOKE === '1';

export function stages(rate) {
  return SMOKE
    ? [{ target: rate, duration: '10s' }, { target: 0, duration: '5s' }]
    : [{ target: rate, duration: '2m' }, { target: rate, duration: '8m' }, { target: 0, duration: '1m' }];
}
