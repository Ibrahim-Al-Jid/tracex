# BE-CLEAN review of the frontend cleanup and the backend stages, 9 December 2026

A review of what the two merged frontend pull requests (#290, #291) and the four backend stages (BE-01 to BE-04) left on
`main` at `e2d1fba`, read from the tree and from real runs, not from the pull request texts. The frontend work was
measured against the 37-item list it was given on 8 December; the backend work against the plan's issues B01 to B30.
Fixes are separate commits on the BE-CLEAN pull request, each with the test that shows it.

## What was run, and what was not

| Check | Where | Result |
|---|---|---|
| `tsc --noEmit`, `eslint src`, generated-types check | frontend, this tree | exit 0 each |
| `vitest run` | frontend | 54 files, 301 tests passed |
| `vite build` | frontend | built; one chunk warning (see D8) |
| `npm audit --omit=dev` | frontend | 0 vulnerabilities |
| `knip` | frontend | see F3 and D9 |
| module boundaries, `scripts/count-boundaries.py` | frontend | 0 module-to-module imports; 42 router mounts (21 pages named twice) |
| `ruff`, `mypy src`, OpenAPI and matrix drift, manifest, CI-file lint, docs paths, traceability, coverage matrix | backend and repository | exit 0 |
| backend record suite | backend, one core | recorded in the pull request, not here |
| Playwright suites (mocked and real), container build, isolation suite, migration ladder from 0026, live providers | not run on this host | cannot verify locally; hosted CI is the evidence for the first four |

## Which lane each finding sits in

Named by stage or pull request, not by person, so the record stays readable without the roster.

| Finding | File | Lane |
|---|---|---|
| F1 | `api/routes/auth.py`, `reset_request` | our side: the line predates the four stages; BE-01.03 moved the file into `api/routes/` and left its behaviour alone |
| F2 | `modules/github_intake/oauth.py` | #290's backend adapter commit; list item 10, which was handed to Owner 1's area |
| F3 | `assessments/execution/AgentActivity.tsx`, `models/api.ts`, `assessments/evidence/api.ts`, `e2e/real/journeys.real.spec.ts` | #290 and #291, frontend |
| F4 | `intelligence/models/catalogue.py` | #290's backend adapter commit; list item 12, Owner 1's area |
| F5 | `accounts.username` in `schema.py` and migration `0028` | #290's account migration; list item 36, Owner 1's area. The column is there and the check was never written, so the gap is in the handover, not in the frontend work |
| D2 | migrations `0028`, `0029` | `0028` from #290 (item 8); `0029` our side (item 9) |
| D3 | `api/deps.py` `conn_dep`, `api/routes/account.py`, `api/routes/scans.py` | the transaction scope is BE-01.02's dependency; the callers are #290's account route (item 6) and our scan route (item 7) |
| D4 | the scan listing (BE-01.04, B10) | BE-01, deferred by the plan's own wording until the contract is decided |
| D5 | `intelligence/agents/redaction.py` | our side; predates the four stages |
| D6 | `backend/pyproject.toml` | our side |
| D7 | `modules/reviews/report_pdf.py`, `intelligence/models/gateway.py` | `report_pdf` is in the BE-02 lane's module and `gateway` is our side |
| D8, D9 | the vite chunk split, the two module barrels | frontend, items 2 and 1 |

Of the five fixes, F1 and F5 sit in files the backend stages touched (F1's file was moved by BE-01.03, F5's column and migration came from #290), F2, F3 and F4 sit in #290's files, and no fix touches a BE-02 file. The suite and the checks are the same for every commit on this pull request: one organized commit per theme, each with the test or check that shows it.

## Fixed in this pull request

| ID | Problem | Evidence | Severity |
|---|---|---|---|
| F1 | A password-reset request delivered the mail inside the request, so an address with an account answered later than an unknown one: a timing difference that tells a caller which addresses are registered. The route's own comment says it must not. | `api/routes/auth.py`, `reset_request`; `test_reset_delivery_runs_after_the_response_has_gone` fails before the change (delivery first) and passes after | medium |
| F2 | The GitHub install flow exchanged the OAuth code for a user token and never revoked it. | `modules/github_intake/oauth.py`; `test_github_oauth_revoke.py`, three of four cases fail without the change | medium |
| F3 | `runTone` was written twice with the same six entries; the real-browser journeys spec redeclared three constants `support.ts` exports; four exports nothing imported. | `knip`, then the two definitions side by side | low |
| F4 | A catalogue model whose listing charged per request, or had a negative, non-finite or unreadable rate, was offered unpriced with no trace. Behaviour is unchanged; the log now names the model and the reason. | `intelligence/models/catalogue.py`; `test_catalogue_pricing_log.py` | low |
| F5 | `accounts.username` had no CHECK constraint; only the service validated it (list item 36). | migration `0030` adds `ck_accounts_username_shape`, NOT VALID then VALIDATE; three tests in `test_migrations.py` (the database refuses six malformed names, the migration refuses to run over a bad row and leaves it alone, the downgrade drops the check). No production database was available; `docs/status.md` carries the count query to run first. | low |

## Checked and holding

Of the 37 frontend items, the ones a tree can show were measured: every module has an `index.ts`; no module imports
another module's internals; the landing animation and its image are gone; every failure line goes through
`ErrorNotice` (one status line in `AuthPanel` is a plain `role="status"` paragraph, not a failure); one `json` test helper; one query-key helper; `shared/components` is gone; the session loading uses
`LoadingBlock`; the theme script is inline and its digest is in the content-security policy; `client.ts` keeps the
server's code on a failed export. Of the backend plan, route ownership (57 routes, each once), the body-size limit, the
single redactor, the storage factory and the worker lease handling have tests that pass in the suite.

## Not fixed, and why

| ID | Finding | Why it is left |
|---|---|---|
| D2 | Migrations 0028 and 0029 take short exclusive locks on `accounts` and `source_snapshots`; 0029 cannot be downgraded once repeat reviews exist (items 8, 9). | Both are applied; the downgrade refusal is stated in the migration. Rewriting an applied migration is not behaviour-safe. |
| D3 | `PUT /v1/account/default-model` and `POST .../scans` read the provider's catalogue while the request's transaction is open (items 6, 7). | A fix was tried and stopped. The transaction is opened by the shared request-scope dependency inside `with c.begin()`; ending it from a route (`rollback` or `commit`) before the network call makes SQLAlchemy 2.1 raise `Can't operate on closed transaction inside context manager` when the dependency exits (reproduced). Doing it properly changes that dependency and both routes' flow, including the scan route's idempotency and account-lock ordering. Nothing was changed; it needs its own design. |
| D4 | Pagination: no newest-first or latest endpoint (B10). | Contract change, deferred by the plan until decided. |
| D5 | `intelligence/agents/redaction.py` stays a 16-line alias (B24). | Removing it touches the NFR-007 traceability row, a boundary test and ADR-031 for no behaviour change. |
| D6 | `httpx` and `httpx2` are both declared (B25). | Both are used: the provider layer classifies the exceptions of both. Keep. |
| D7 | `report_pdf.py` (896 lines) and `models/gateway.py` (656 lines) are still large (item 28). | Structural splits of code with no failing test; riskier than the gain. |
| D8 | The vendor chunk is 778 kB, above the 500 kB build warning. | It is the deliberate cache split (item 2). The warning stays visible on purpose. |
| D9 | `modules/home/index.ts` and `modules/landing/index.ts` are imported by nothing. | They are the module doors the boundary rule asks for; nothing needs them yet. |
