# Live check: real-model-journey-free-key2

- Date: 2026-12-04T21:44:19Z
- Commit: 20d3914
- Command: `sh -c 'cd frontend && TRACEX_REAL_MODEL_KEY="$(cat "$KEY_FILE")" TRACEX_REAL_MODEL_PROVIDER=openrouter npm run test:e2e:real -- model-journey'`
- Exit code: 0
- Duration: 87.3 s

## Output

```
> tracex-web@0.1.0 test:e2e:real
> playwright test -c playwright.real.config.ts model-journey


Running 1 test using 1 worker

  ✓  1 e2e/real/model-journey.real-model.spec.ts:29:1 › verifies a real provider connection, pins it to a scan and opens a report that records the model use (1.4m)

  1 passed (1.4m)
```
