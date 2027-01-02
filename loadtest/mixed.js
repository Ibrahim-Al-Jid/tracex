// The three read and write paths together: status polls, report reads and scan creations.
//
//   k6 run -e BASE_URL=... -e SESSION_COOKIE=... -e CSRF_TOKEN=... -e PROJECT_ID=... -e ASSET_ID=... \
//          -e SCAN_ID=... loadtest/mixed.js
//
// The rates are structure.md section 3's: 50 polls/s, 20 report reads/s, 2 scan creations/s. A creation is cancelled
// immediately, because one account may hold one active review (ADR-016, active_reviews_per_account): without the
// cancel, the second creation onward would measure the quota refusal instead of the write path. A refusal that still
// arrives is counted as `scan_create_refused` and is not a failed request.
import { ASSET, API, PROJECT, SCAN, headers, http, idempotencyKey, jsonHeaders, stages, quotaRefusal } from './lib/common.js';
import { check } from 'k6';
import { Counter } from 'k6/metrics';

const completed = new Counter('scan_cancelled');
const refused = new Counter('scan_create_refused');

const steady = (rate, fn) => ({
  executor: 'ramping-arrival-rate',
  startRate: Math.max(1, Math.round(rate / 10)),
  timeUnit: '1s',
  preAllocatedVUs: Math.max(10, rate),
  maxVUs: Math.max(40, rate * 4),
  exec: fn,
  stages: stages(rate),
});

export const options = {
  scenarios: {
    polls: steady(50, 'poll'),
    reports: steady(20, 'report'),
    creations: steady(2, 'create'),
  },
  thresholds: {
    ...(__ENV.IDLE_WORKER === '1' ? {} : { scan_cancelled: ['count>0'] }),
    checks: ['rate==1'],
    'http_req_duration{name:status}': ['p(95)<150'],
    'http_req_duration{name:report}': ['p(95)<300'],
    'http_req_failed{name:status}': ['rate<0.001'],
    'http_req_failed{name:report}': ['rate<0.001'],
  },
};

export function poll() {
  const res = http.get(API.status(PROJECT, SCAN), { headers: headers(), tags: { name: 'status' } });
  check(res, { 'status answered 200': (r) => r.status === 200 });
}

export function report() {
  const res = http.get(API.report(PROJECT, SCAN), { headers: headers(), tags: { name: 'report' } });
  check(res, { 'report answered 200': (r) => r.status === 200 });
}

export function create() {
  const created = http.post(API.createScan(PROJECT), JSON.stringify({ asset_id: ASSET }), {
    headers: jsonHeaders({ 'Idempotency-Key': idempotencyKey('scan') }),
    tags: { name: 'scan_create' },
  });
  completed.add(0);
  const limited = quotaRefusal(created);
  if (!check(created, { 'created or quota': (r) => r.status === 202 || limited })) return;
  if (limited) {
    refused.add(1);
    return;
  }
  let scanId;
  try {
    scanId = created.json('scan_id');
  } catch {
    scanId = null;
  }
  if (!check(scanId, { 'scan id returned': (id) => typeof id === 'string' && id.length > 0 })) return;
  const cancelled = http.post(API.cancel(PROJECT, scanId), null, {
    headers: jsonHeaders({ 'Idempotency-Key': idempotencyKey('cancel') }),
    tags: { name: 'scan_cancel' },
  });
  if (check(cancelled, { 'cancel answered 202': (r) => r.status === 202 })) completed.add(1);
}
