// The status poll on its own: the hottest endpoint, and the one whose load is set by people rather than by scans.
//
//   k6 run -e BASE_URL=... -e SESSION_COOKIE=... -e PROJECT_ID=... -e SCAN_ID=... loadtest/poll.js
//
// The target is structure.md section 3: 50 polls per second at p95 under 150 ms, sustained. The first two minutes ramp
// to the target, the next eight hold it, the last one drops back to zero, so the steady-state window is 8 of 11 minutes.
import { API, PROJECT, SCAN, headers, http, stages } from './lib/common.js';
import { check } from 'k6';

export const options = {
  scenarios: {
    poll: {
      executor: 'ramping-arrival-rate',
      startRate: 5,
      timeUnit: '1s',
      preAllocatedVUs: 20,
      maxVUs: 120,
      stages: stages(50),
    },
  },
  thresholds: {
    'http_req_duration{name:status}': ['p(95)<150'],
    'http_req_failed{name:status}': ['rate<0.001'],
  },
};

export default function () {
  const res = http.get(API.status(PROJECT, SCAN), { headers: headers(), tags: { name: 'status' } });
  check(res, {
    'status answered 200': (r) => r.status === 200,
    'the answer is this scan': (r) => r.status === 200 && r.json('scan_id') === SCAN,
  });
}
