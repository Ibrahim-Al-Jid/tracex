# Repository notes for contributors

Technical rules for anyone changing this repository. They are short on purpose: the reasoning lives in the blueprints,
the ADRs and [structure.md](../architecture.md).

- Backend: `backend/` (Python 3.12, FastAPI, SQLAlchemy, Alembic). Run the tests with `cd backend && python -m pytest`.
  A PostgreSQL server is needed: set `TRACEX_TEST_DATABASE_URL`, or let `pgserver` start an embedded one.
- Schema changes: edit `backend/src/tracex/infrastructure/database/schema.py`, then add a new migration. Never edit
  `0001_r1_core.py`. The drift test must pass.
- Sandbox: `sandbox/`. The worker may only run registered tools through `runner.py`. Add a negative test for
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
  `catalog/weaknesses/` and `catalog/checks/` and committed. Regenerate it in the same change that moves either:
  `node frontend/scripts/generate-security-catalog.mjs`. The `security-catalog` CI job fails when it is stale, and it
  runs on a backend change as well as a frontend one, because the registry is under `catalog/`.
- Stage by path, never with `git add -A` or `git add .`: a leftover untracked directory goes in with it, and it has
  happened here. A blanket add put 71 local-only files into a branch on 7 December, including a corpus environment
  example the secret scan reports as fourteen findings and a set of stale documentation paths that failed the docs
  guard. The two local-only trees (the evaluation corpus, and the old layout's leftovers with Playwright output inside
  them) are in the ignore file now, which is the prevention; the habit is the second line of defence, because a tree
  that is not ignored today can be swept in tomorrow. Look at `git status` and `git diff --cached --stat` before every
  commit.
- Read a rewritten branch before you call it pushed. After any rebase, squash or force-push, diff the rewritten branch
  against main and read the file list; a file in that list the author never touched is a defect in the rewrite, full
  stop, and the branch's own tests pass either way. A squash of two commits once recorded the deletion of a record a
  different author had merged hours earlier, because the reset landed on main as it stood after that merge while the
  worktree still held the older tree. The diff against main was the only place it showed.
- A move is not an addition, but the size check thinks it is: `scripts/check_change_size.py` counts the files a change
  adds and turns rename detection off, so a folder moved rather than edited counts as new bytes and a change that adds
  more than 500 files or 5 MiB fails until it takes the `large-change` label. Moving the pinned advisory snapshot reads
  as a 38 MB addition. The check should count a move as a move; until it does, a move of that size needs the label.
- Script names are verb-first. Four are still noun-first, and that is a deliberate deferral rather than an oversight:
  `scripts/rules_manifest.py`, `scripts/advisory_snapshot.py`, `scripts/version_manifest.py` and
  `scripts/exploit_signals.py`. Three are called from a workflow (`version_manifest.py` and `advisory_snapshot.py` by
  `ci.yml`, `exploit_signals.py` by `advisory-refresh.yml`) and the fourth from nothing at all, so the rename belongs
  in one commit that changes the script and every caller together.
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
