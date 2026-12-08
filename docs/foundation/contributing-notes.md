# Repository notes for contributors

Technical rules for anyone changing this repository. They are short on purpose: the reasoning lives in the blueprints,
the ADRs and [structure.md](../architecture.md).

- Backend: `backend/` (Python 3.12, FastAPI, SQLAlchemy, Alembic). Run the tests with `cd backend && python -m pytest`.
  A PostgreSQL server is needed: set `TRACEX_TEST_DATABASE_URL`, or let `pgserver` start an embedded one.
- Schema changes: edit `backend/src/tracex/infrastructure/database/schema.py`, then add a new migration. Never edit
  `0001_r1_core.py`. The drift test must pass.
- Sandbox: `analyzer-runtime/`. The worker may only run registered tools through `runner.py`. Add a negative test for
  any new capability.
- Evidence stores locators and digests, never source snippets. Never log secrets.
- Limits come from `configs/limits.json` only.
- A document that names a repository path must name one that exists: `scripts/check_docs_paths.py` reads every
  Markdown file and fails the `docs-paths` CI job on a stale one. Moving a path means updating every reference to
  it in the same change.
- The generated contract files (`contracts/openapi/tracex.openapi.json` and `frontend/src/generated/schema.d.ts`)
  are committed and checked by CI. Regenerate them in the same commit as the change that moves them; never resolve a
  conflict in them by hand.
- The public security catalogue (`frontend/src/generated/security-catalog.ts`) is generated from
  `engine/weaknesses/` and `engine/checks/` and committed. Regenerate it in the same change that moves either:
  `node frontend/scripts/generate-security-catalog.mjs`. The `security-catalog` CI job fails when it is stale, and it
  runs on a backend change as well as a frontend one, because the registry is under `engine/`.
- Stage by path, never with `git add -A` or `git add .`: a leftover untracked directory goes in with it. Look at
  `git status` and `git diff --cached --stat` before every commit. CI fails a pull request that adds more than 500
  files or 5 MiB (`scripts/check_change_size.py`); a change that is large on purpose takes the `large-change` label.
- Before a push, run `make no-key-checks` (it includes the version manifest, the authorization matrix and the CI-file
  lint). The generated files go stale when their source moves, and CI is a slow way to find out.
- `secret-scan` reads the history of the commit under test, not every branch. A finding there is in this branch or in
  main, never in someone else's branch.
- Web: `cd frontend && npm ci`, then `npm test` (vitest), `npm run lint`, `npm run typecheck` and `npm run build`.
  The Playwright journeys need a browser once (`npx playwright install chromium`), then `npm run test:e2e`. They
  start the dev server on 127.0.0.1:4173 themselves and answer the API by route interception, so no backend and no
  database are needed. vitest excludes `e2e/` on purpose; keep the two runners apart.
- Web screens are built on the token layer in `frontend/src/design-system/index.css` and the primitives in
  `frontend/src/shared/ui`. Status and severity are never carried by colour alone.
