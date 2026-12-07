<!-- docs-paths: historical — a dated record of what happened; the paths it names are the ones that existed when it was written. -->

# Live run: a validated finding, produced live (2026-12-06)

- Run by the agent against the local harness, not in CI. Nothing paid: the provider call cost 0.
- Provider and model: OpenRouter, `recursive/flint-v1.1:free`, upstream `recursive` (the endpoint's own tag is
  `recursive/bf16`, and the short name routes to it too: both were probed on 6 December and both answer), through the
  development-only
  no-ZDR path (`TRACEX_ENVIRONMENT=development`, `TRACEX_E2E_ALLOW_NO_ZDR=1`, `TRACEX_E2E_OPENROUTER_MODEL`,
  `TRACEX_E2E_OPENROUTER_UPSTREAM`). The shipped zero-data-retention policy was NOT exercised.
- Real Semgrep 1.187.0 under bubblewrap, a real Postgres, the API and the worker. Fixture:
  `rules/configuration/fixtures/positive/app.js` from this public repository, with account code sharing switched ON.
- Test: `backend/tests/test_r16_live_opt_in_scan.py`, passed in 37 s. The facts below were captured by re-running the
  same flow once more with a report dump; the raw dump is not committed because it carries a connection id and a key
  fingerprint, and every fact that matters is in the table.

The 3,977-token and about-44-second figures in this record come from the run itself and cannot be reproduced from
the repository: no report JSON for this run was committed, so nothing here can be re-read or re-checked against an
artifact. The later completed run has its report committed beside its record.

## What the two scans did

| Scan | State | Model calls | Charged tokens | Finding | Validation |
| --- | --- | --- | --- | --- | --- |
| opted in (`model_connection_id` named) | partial | 1 | 3,977 | WK-001, origin rule | `validated`, E3 |
| not opted in | completed | 0 | 0 | WK-001, origin rule | `validated`, E3 |

The opted-in report's model block names the connection, provider `openrouter` and model `recursive/flint-v1.1:free`;
the other report's model block is empty, so the per-scan opt-in is what decides whether a model is used.

## The validated finding

WK-001 (Express session cookie `secure: false`, `app.js` line 4), `validation_state: validated`, evidence level E3,
confidence `high`, priority P2, with all five predicates passing: `locator_resolves`, `in_checked_scope`,
`deterministic_observation`, `capability_supported`, `reviewed_rule_matched`. This is the first finding in this project
to reach E3 in a live run, and it is what promoting `CAP-WK-001-express-session` to `supported` makes possible; see
[validation-ceiling.md](../../foundation/validation-ceiling.md).

## What did not happen, and why the run is partial

- AGT-001 (specialist) ended `model_unavailable`, and the cause is a timeout, not a bad answer. The report's fallback
  block for that unit records `reason: "timeout"`, one provider call and 3,977 tokens charged; the profile gave the call
  a 30-second ceiling (the free entry inherited the paid catalogue entry's `timeout_seconds`) and the same request to
  this endpoint takes about 44 seconds. `model_unavailable` is the code for an outage (provider unavailable, timeout,
  rate limit or an exhausted deadline); an answer that arrives but does not match the schema is `invalid_model_output`,
  which is a different outcome and a different message. The deterministic finding is unchanged by that.
- AGT-002 was skipped: the fixture has no lockfile, so the dependency task had nothing to read.
- AGT-003 (conditional reviewer) was not called: the only candidate was already `validated`, and `needs_reviewer` is
  true only for `needs_review` candidates. That is the intended behaviour, not a failure.
- So the run proves the validation path end to end with a real provider call, and it does not prove a completed
  specialist analysis. That was closed later the same day: see
  [2026-12-06-live-run-specialist-completed.md](2026-12-06-live-run-specialist-completed.md), where the specialist
  completed and the claim it read is the one the policy validated.
