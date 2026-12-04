# Real-model journey: how to run it

Status: **prepared, not run.** The spec exists and is skipped without a key. Nobody on this change has run it against a real provider, so nothing here claims it passes.

## What it is

`apps/web/e2e/real/model-journey.real-model.spec.ts` is the twin of `model-scan.real.spec.ts` with a real provider in place of the offline `fake` one. In one browser session, on a throwaway account, it:

1. adds a connection for the provider named in the environment, typing the key only into the API key field, and checks the field is empty afterwards;
2. verifies the connection and waits for `ready`;
3. checks code sharing is still off;
4. creates a project, uploads the Express fixture archive and picks the connection in the model picker;
5. starts the scan, checks the request carries a `model_connection_id`, waits for the report and opens it;
6. checks the report has a "Model use" section that names the provider and records at least one call. Zero calls with
   a key set fails the spec: a run that reached the page but not the model is not a pass for "a model was used".

It skips itself when `TRACEX_REAL_MODEL_KEY` is not set, so the `web-e2e-real` CI job and a plain `npm run test:e2e:real` are unchanged.

## How to run it

Bring up the same stack the `web-e2e-real` job uses (PostgreSQL, migrations, the API on 127.0.0.1:8000, one worker with the pinned Semgrep and OSV-Scanner). Then, from `apps/web`:

```
TRACEX_REAL_MODEL_KEY=<key> TRACEX_REAL_MODEL_PROVIDER=openrouter npm run test:e2e:real -- model-journey
```

`TRACEX_REAL_MODEL_PROVIDER` defaults to `openrouter`. Pass the key through the environment only: the spec never prints it, writes it to a file or puts it in a trace on purpose, but a Playwright trace (`trace: on-first-retry`) records page actions, so delete the `test-results` folder after a run that retried.

## Running it without the shipped zero-data-retention policy

The committed policy requires Zero Data Retention from OpenRouter, and a free endpoint cannot meet it: free endpoints
answer 404 "No endpoints found matching your data policy" to a request that requires it. A keyless or free-key
environment therefore cannot drive this journey at all, so the application has one development-only path that turns the
requirement off and uses a free model instead:

```
TRACEX_ENVIRONMENT=development \
TRACEX_E2E_ALLOW_NO_ZDR=1 \
TRACEX_E2E_OPENROUTER_MODEL=nvidia/nemotron-3-ultra-550b-a55b:free \
TRACEX_E2E_OPENROUTER_UPSTREAM=Nvidia \
  <the API and the worker>
```

`TRACEX_E2E_ALLOW_NO_ZDR` is off by default, and settings refuse it outside `development`: an API or worker that has it
set in any other environment fails at startup with a typed error instead of starting without the policy. It also refuses
to be on without a model and an upstream, because a relaxed policy with no model behind it would dispatch to the paid
catalogue entry. The three names are `E2E_`-prefixed on purpose: `TRACEX_TEST_ALLOW_NO_ZDR` and the
`TRACEX_TEST_OPENROUTER_*` names already belong to the credential-gated live tests in
`backend/tests/test_model_gateway_live.py`, which relax their own adapter and nothing else.

The free model keeps the catalogue entry's generation bounds: 2,048 output tokens and a 30-second request timeout. A
free endpoint slower than that times out, and the run records a failed call rather than an answer.

**A run through this path does not prove the shipped policy.** It proves the journey works end to end on a free
endpoint with the requirement off. It says nothing about whether the shipped gateway requires Zero Data Retention, about
a paid endpoint, or about routing restrictions: those are pinned by `backend/tests/test_model_gateway.py`, not by a run
of this spec. Record such a run as a journey run on a free endpoint, never as evidence for the zero-data-retention
policy.

## What the person running it should read off

- The run result: passed, failed or skipped, and the Playwright output.
- On the report screen, the "Model use" line: the provider, the model names, the number of calls and the charged tokens. The spec fails on zero calls while `TRACEX_REAL_MODEL_KEY` is set, because a `ready` connection and no call means the review sent nothing to the model or the call was refused, and a green run would claim a model was used. `TRACEX_REAL_MODEL_ALLOW_ZERO_CALLS=1` is the explicit no-key mode that lets a run finish on zero calls; it is for a deliberate check of the page, and it proves nothing about the model.
- The coverage records and limitations, for any specialist that failed (for example `invalid_model_output`).

## What it proves and what it does not

It proves, if it passes: the browser can add, verify and pin a real connection, the API accepts the pinned id, a worker finishes a run, the stored report names the provider and records at least one model call. With `TRACEX_E2E_ALLOW_NO_ZDR` set it proves that on a free endpoint with the zero-data-retention requirement off, which is not the shipped configuration.

It does not prove: the quality of any model answer, that source was ever sent (code sharing stays off on purpose), behaviour under rate limits or provider errors, anything about a provider other than the one named, or the shipped zero-data-retention policy when the run used the no-ZDR path. Verification sends no prompt and no code, so a `ready` connection says the credential and the call work, nothing more.

## Recording a run

Record the date, the commit, the provider and model names from the report, the result, the call count, and whether the run used the no-ZDR test path. Do not record the key, a connection id, a run id or a provider response body in the repository.
