<!-- docs-paths: historical — a dated record of what happened; the paths it names are the ones that existed when it was written. -->

# Live run: a specialist completed and its claim is validated (2026-12-06)

- Run by the agent against the local harness, not in CI. Nothing paid: the provider call cost 0.
- Provider and model: OpenRouter, `nvidia/nemotron-3-ultra-550b-a55b:free`, upstream `nvidia`, through the
  development-only no-ZDR path (`TRACEX_ENVIRONMENT=development`, `TRACEX_E2E_ALLOW_NO_ZDR=1`,
  `TRACEX_E2E_OPENROUTER_MODEL`, `TRACEX_E2E_OPENROUTER_UPSTREAM`). The shipped zero-data-retention policy was NOT
  exercised.
- Real Semgrep 1.187.0 under bubblewrap, a real Postgres, the API and the worker. Fixture:
  `rules/configuration/fixtures/positive/app.js` from this public repository, with account code sharing switched ON.
- Test: `backend/tests/test_r16_live_opt_in_scan.py`, passed in 23 s. The report it produced is committed next to this
  file as `2026-12-06-live-run-specialist-completed.json`, with the model connection id replaced by `redacted` and
  every number left as it was; nothing else in it was edited.

## What the two scans did

| Scan | State | Model calls | Charged tokens | Specialist | Claim |
| --- | --- | --- | --- | --- | --- |
| opted in (`model_connection_id` named) | completed | 1 | 1,595 | AGT-001 `executed`, 1 of 1 observation reviewed | WK-001, `validated`, E3 |
| not opted in | completed | 0 | 0 | none | WK-001, `validated`, E3 |

The opted-in report's model block names provider `openrouter` and model `nvidia/nemotron-3-ultra-550b-a55b:free`; the
other report's model block is empty, so the per-scan opt-in is what decides whether a model is used. No degraded
fallback is recorded for either run, so no provider call ended as an outage.

## The specialist's answer, on the validated claim

AGT-001 answered `disposition: candidates` with no candidate of its own and one interpretation of the observation it
was given. That interpretation is recorded on the validated finding, in its `agent_notes`:

> The observation correctly identifies a session cookie configuration with `secure: false` at line 4 of app.js. ...
> however, the observation does not reveal whether TLS terminates at a reverse proxy or load balancer, which would
> affect real-world risk.

So the specialist ran, read the source it was shown, and its reading landed on the claim that the policy then
validated. It proposed no additional instance, which is the honest answer for a five-line file.

## The validated claim

WK-001 (Express session cookie `secure: false`, `app.js` line 4), `validation_state: validated`, evidence level E3,
method `deterministic_rule`, confidence `high`, priority P2, all five predicates passing: `locator_resolves`,
`in_checked_scope`, `deterministic_observation`, `capability_supported`, `reviewed_rule_matched`. This is the second
live run to reach E3, after [the one earlier today](2026-12-06-live-run-free-model.md), and the first in which a
specialist completed as well.

## What this run does not prove

- It does not prove the shipped zero-data-retention policy: the free endpoint cannot meet it, so the run went through
  the development-only path that turns it off. That is what `TRACEX_E2E_ALLOW_NO_ZDR` is for and settings refuse it
  outside `development`.
- It does not prove a specialist's own candidate can be validated. A candidate only a model proposed can reach E1 and
  `needs_review`, never E3: `deterministic_observation` needs an observation a reviewed check produced, and
  `validation/policy.py` is explicit that a model can never promote a claim. The claim validated here is the
  rule-backed one, and the specialist's contribution is the interpretation recorded on it.
- It does not prove that a free endpoint does this every time. The same request answered with an abstention that also
  carried an interpretation, which `specialist-output-1` refuses, on three of four probes on this date; that answer
  makes the specialist `invalid_model_output` and the run `partial`. The test therefore attempts the opted-in scan up
  to three times and asserts the outcome of a run that finished. The schema refuses an abstention that carries an
  interpretation, and the AGT-001 prompt does not say so: that is a real gap between the prompt and the schema, listed
  for Ibrahim rather than fixed here.
- It does not prove anything about a paid model, a second provider, or a deployment.
