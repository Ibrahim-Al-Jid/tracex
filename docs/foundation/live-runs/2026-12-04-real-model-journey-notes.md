# Real-model journey, 2026-12-04: what the two runs show

Both runs: commit 20d3914, `model-journey` spec, OpenRouter, free `nvidia/nemotron-3-ultra-550b-a55b:free` with upstream Nvidia, through the development-only no-ZDR path (`TRACEX_E2E_ALLOW_NO_ZDR=1`). The key was read from a private file, shown as `<KEY_FILE>`, and never printed. Nothing was spent.

## Run 1: capped, hollow (`2026-12-04-real-model-journey-run1-capped-hollow.md`)

Playwright passed, but the report's Model use line was 3 calls, 0 tokens. All 3 calls were `rate_limited` (the free daily cap). The spec only requires calls > 0, so it passed. The run state was `partial` with AGT-001 and AGT-003 reporting `model_unavailable`. This run does not show that a model answered.

## Run 2: calls answered (`2026-12-04-real-model-journey-run2-free-nemotron.md`)

Playwright passed (1.4 min). Model use line: `openrouter (nvidia/nemotron-3-ultra-550b-a55b:free): 5 calls, 8,780 tokens`, not stopped at the budget. The run state was `partial`.

- 4 of 5 calls completed. 1 of 5 calls was `malformed_response` and was charged 3,248 tokens.
- AGT-001 was shown source for 0 of 3 observations (code sharing is off on purpose).
- AGT-003 left 1 of 3 candidates unreviewed (`invalid_model_output`); the deterministic decisions stand.
- AGT-002 was skipped: the fixture has no lockfile.

## What it proves

The browser can add, verify and pin a real OpenRouter connection, the API accepts it, a worker finishes a run, and the stored report names the provider and model with real calls and tokens.

## What it does not prove

- The shipped zero-data-retention policy: the requirement was off, on a free endpoint.
- Answer quality: one run, a small fixture, and 1 of 5 calls came back malformed.
- Behaviour under rate limits: run 1 hit the cap, but the spec does not assert on it.
- A paid endpoint, or any provider other than OpenRouter.

The Model use line was read from the stored report, because the spec does not print it.
