// The upload path: intent, content, finalize, at 5 uploads per second of one 10 MiB archive.
//
//   k6 run -e BASE_URL=... -e SESSION_COOKIE=... -e CSRF_TOKEN=... -e PROJECT_ID=... -e ASSET_ID=... \
//          -e ARCHIVE=loadtest/.data/archive-10m.zip -e ARCHIVE_DIGEST=... loadtest/upload.js
//
// The archive is read once per VU at start, so the scenario measures the upload path and not the file system. Finalize
// expands the archive in memory under the configured limits (known-gaps.md), which is the bound this scenario is meant
// to find: it is the reason the target is 5 per second and not 50.
import { API, ASSET, PROJECT, absolute, http, idempotencyKey, jsonHeaders, stages, writeHeaders, quotaRefusal } from './lib/common.js';
import { check } from 'k6';
import { Counter } from 'k6/metrics';

// The upload bucket is 30 burst then one token per two seconds per account (rate_limit.py, DEFAULT_RULES), so a run at
// five per second is refused most of the time after the first thirty. A refusal is counted here instead of being read
// as an upload failure: it is the limiter working, not the path breaking.
const completed = new Counter('uploads_completed');
const refused = new Counter('upload_refused');

// k6 resolves a relative path against this file, so the default is the data directory next to it; the seed script
// passes an absolute path in ARCHIVE.
const archive = open(__ENV.ARCHIVE || '.data/archive-10m.zip', 'b');
const digest = __ENV.ARCHIVE_DIGEST;

export const options = {
  scenarios: {
    uploads: {
      executor: 'ramping-arrival-rate',
      startRate: 1,
      timeUnit: '1s',
      preAllocatedVUs: 10,
      maxVUs: 40,
      stages: stages(5),
    },
  },
  thresholds: {
    checks: ['rate==1'],
    ...(__ENV.IDLE_WORKER === '1' ? {} : { uploads_completed: ['count>0'] }),
    'http_req_duration{name:upload_finalize}': ['p(95)<2000'],
    'http_req_failed{name:upload_finalize}': ['rate<0.001'],
  },
};

export default function () {
  const intent = http.post(
    API.uploadIntent(PROJECT),
    JSON.stringify({ asset_id: ASSET, expected_size: archive.byteLength, expected_digest: digest }),
    { headers: jsonHeaders({ 'Idempotency-Key': idempotencyKey('intent') }), tags: { name: 'upload_intent' } },
  );
  completed.add(0);
  if (quotaRefusal(intent)) {
    check(intent, { 'upload quota correctly refused': () => true });
    refused.add(1);
    return;
  }
  if (!check(intent, { 'intent answered 201': (r) => r.status === 201 })) {
    return;
  }
  const body = intent.json();
  const stored = http.put(absolute(body.upload_url), archive, {
    headers: writeHeaders({ 'Content-Type': 'application/zip', 'Idempotency-Key': idempotencyKey('content') }),
    tags: { name: 'upload_content' },
  });
  if (!check(stored, { 'content answered 204': (r) => r.status === 204 })) {
    return;
  }
  const finalized = http.post(
    API.finalize(PROJECT),
    JSON.stringify({ intent_id: body.id }),
    { headers: jsonHeaders({ 'Idempotency-Key': idempotencyKey('finalize') }), tags: { name: 'upload_finalize' } },
  );
  if (check(finalized, { 'finalize answered 201': (r) => r.status === 201 })) completed.add(1);
}
