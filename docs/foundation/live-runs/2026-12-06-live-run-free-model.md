# Live run: a validated finding, produced live (2026-12-06)

- Run by the agent against the local harness, not in CI. Nothing paid: the provider call cost 0.
- Provider and model: OpenRouter, `recursive/flint-v1.1:free`, upstream `recursive`, through the development-only
  no-ZDR path (`TRACEX_ENVIRONMENT=development`, `TRACEX_E2E_ALLOW_NO_ZDR=1`, `TRACEX_E2E_OPENROUTER_MODEL`,
  `TRACEX_E2E_OPENROUTER_UPSTREAM`). The shipped zero-data-retention policy was NOT exercised.
- Real Semgrep 1.187.0 under bubblewrap, a real Postgres, the API and the worker. Fixture:
  `rules/configuration/fixtures/positive/app.js` from this public repository, with account code sharing switched ON.
- Test: `backend/tests/test_r16_live_opt_in_scan.py`, passed in 37 s. The facts below were captured by re-running the
  same flow once more with a report dump; the raw dump is not committed because it carries a connection id and a key
  fingerprint, and every fact that matters is in the table.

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
[validation-ceiling.md](../validation-ceiling.md).

## What did not happen, and why the run is partial

- AGT-001 (specialist) ended `model_unavailable`: the free endpoint answered the verification call and one generation,
  but the specialist's structured answer did not come back usable. The deterministic finding is unchanged by that.
- AGT-002 was skipped: the fixture has no lockfile, so the dependency task had nothing to read.
- AGT-003 (conditional reviewer) was not called: the only candidate was already `validated`, and `needs_reviewer` is
  true only for `needs_review` candidates. That is the intended behaviour, not a failure.
- So the run proves the validation path end to end with a real provider call, and it does not prove a completed
  specialist analysis. A run in which a specialist completes and its claim is validated is still outstanding.
