<!-- docs-paths: historical — a dated record of what happened; the paths it names are the ones that existed when it was written. -->

# Live check: first scan with source shown to a real model (2026-12-05)

- Commit: `637b6d7` plus the test edits in this branch. Run by the agent, not in CI.
- Provider and model: OpenRouter, `nvidia/nemotron-3-ultra-550b-a55b:free`, upstream Nvidia, through the
  development-only no-ZDR path (`TRACEX_ENVIRONMENT=development`, `TRACEX_E2E_ALLOW_NO_ZDR=1`). The shipped
  zero-data-retention policy was NOT exercised. Free key, nothing paid.
- What was sent: only `rules/configuration/fixtures/positive/app.js` from this public repository, with account code
  sharing switched ON through `PUT /v1/account/code-sharing`. Nothing else.
- Test: `backend/tests/test_r16_live_opt_in_scan.py` (through `POST /scans`, the API, the worker, real Semgrep 1.187.0
  under bubblewrap, a real provider call). It now turns code sharing on and asserts a specialist was shown source.

## What happened

| Run | Code sharing | State | Calls | Tokens | Source shown to AGT-001 | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| A | off (the old test) | partial | 2 | 4,254 | 0 of 1 | AGT-003 `invalid_model_output` |
| B | on | partial | 2 | 5,088 | yes (the "0 of 1" line is gone) | AGT-003 `invalid_model_output` |

Run B detail: one finding, from the Semgrep rule (`origin: rule`, medium: Express session cookie `secure: false`,
`app.js` line 4). AGT-001 read the source and attached a note to it that correctly names line 4, the `secure: false`
setting and the `httpOnly: true` beside it. Its confidence is `low` and `needs_review` is true. No finding came from
model review: the model confirmed a static finding and added no new one. AGT-003 had one candidate and the model's
answer was invalid, so it was not reviewed and the deterministic decision stands. AGT-002 was skipped (no lockfile in
the fixture), so the run is `partial` by design. The scan with no connection completed and reported no model.

Malformed-response rate on this run: 1 of 2 calls (50%), and 1 of 2 in run A. Two runs on one fixture are not a rate.

## What this does and does not show

It shows a real model call carrying real source through the whole pipeline, and a model note attached to a finding. It
does not show model quality, any detection the static rules lack, a result under the shipped ZDR policy, a paid model,
or behaviour on more than one 7-line file.
