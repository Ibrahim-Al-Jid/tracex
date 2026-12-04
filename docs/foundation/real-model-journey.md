# Real-model journey: how to run it

Status: **prepared, not run.** The spec exists and is skipped without a key. Nobody on this change has run it against a real provider, so nothing here claims it passes.

## What it is

`apps/web/e2e/real/model-journey.real-model.spec.ts` is the twin of `model-scan.real.spec.ts` with a real provider in place of the offline `fake` one. In one browser session, on a throwaway account, it:

1. adds a connection for the provider named in the environment, typing the key only into the API key field, and checks the field is empty afterwards;
2. verifies the connection and waits for `ready`;
3. checks code sharing is still off;
4. creates a project, uploads the Express fixture archive and picks the connection in the model picker;
5. starts the scan, checks the request carries a `model_connection_id`, waits for the report and opens it;
6. checks the report has a "Model use" section that names the provider.

It skips itself when `TRACEX_REAL_MODEL_KEY` is not set, so the `web-e2e-real` CI job and a plain `npm run test:e2e:real` are unchanged.

## How to run it

Bring up the same stack the `web-e2e-real` job uses (PostgreSQL, migrations, the API on 127.0.0.1:8000, one worker with the pinned Semgrep and OSV-Scanner). Then, from `apps/web`:

```
TRACEX_REAL_MODEL_KEY=<key> TRACEX_REAL_MODEL_PROVIDER=openrouter npm run test:e2e:real -- model-journey
```

`TRACEX_REAL_MODEL_PROVIDER` defaults to `openrouter`. Pass the key through the environment only: the spec never prints it, writes it to a file or puts it in a trace on purpose, but a Playwright trace (`trace: on-first-retry`) records page actions, so delete the `test-results` folder after a run that retried.

## What the person running it should read off

- The run result: passed, failed or skipped, and the Playwright output.
- On the report screen, the "Model use" line: the provider, the model names, the number of calls and the charged tokens. The spec accepts any number of calls, including zero, because what the review sends to a model at a given commit is not something the spec should guess. A count of zero with a `ready` connection is a finding to record, not a pass for "a model was used".
- The coverage records and limitations, for any specialist that failed (for example `invalid_model_output`).

## What it proves and what it does not

It proves, if it passes: the browser can add, verify and pin a real connection, the API accepts the pinned id, a worker finishes a run and the stored report names the provider.

It does not prove: the quality of any model answer, that source was ever sent (code sharing stays off on purpose), behaviour under rate limits or provider errors, or anything about a provider other than the one named. Verification sends no prompt and no code, so a `ready` connection says the credential and the call work, nothing more.

## Recording a run

Record the date, the commit, the provider and model names from the report, the result, and the call count. Do not record the key, a connection id, a run id or a provider response body in the repository.
