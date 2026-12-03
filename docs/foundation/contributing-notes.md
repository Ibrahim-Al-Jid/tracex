# Repository notes for contributors

Technical rules for anyone changing this repository. They are short on purpose: the reasoning lives in the blueprints,
the ADRs and [structure.md](structure.md).

- Backend: `backend/` (Python 3.12, FastAPI, SQLAlchemy, Alembic). Run the tests with `cd backend && python -m pytest`.
  A PostgreSQL server is needed: set `TRACEX_TEST_DATABASE_URL`, or let `pgserver` start an embedded one.
- Schema changes: edit `backend/src/tracex/infrastructure/database/schema.py`, then add a new migration. Never edit
  `0001_r1_core.py`. The drift test must pass.
- Sandbox: `analyzer-runtime/`. The worker may only run registered tools through `runner.py`. Add a negative test for
  any new capability.
- Evidence stores locators and digests, never source snippets. Never log secrets.
- Limits come from `configs/limits.json` only.
- Evaluation code in `evaluation/` must not import product code.
- The generated contract files (`contracts/openapi/tracex-r1.openapi.json` and `apps/web/src/generated/schema.d.ts`)
  are committed and checked by CI. Regenerate them in the same commit as the change that moves them; never resolve a
  conflict in them by hand.
- Web: `cd apps/web && npm ci`, then `npm test` (vitest), `npm run lint`, `npm run typecheck` and `npm run build`.
  The Playwright journeys need a browser once (`npx playwright install chromium`), then `npm run test:e2e`. They
  start the dev server on 127.0.0.1:4173 themselves and answer the API by route interception, so no backend and no
  database are needed. vitest excludes `e2e/` on purpose; keep the two runners apart.
- Web screens are built on the token layer in `apps/web/src/styles/index.css` and the primitives in
  `apps/web/src/components/ui`. Status and severity are never carried by colour alone, and a new screen ships with
  its axe check.
