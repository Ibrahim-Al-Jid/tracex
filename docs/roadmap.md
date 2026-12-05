# TraceX roadmap and stage status   

This file (`docs/roadmap.md`) is the single reference for stage status. The Blueprint is the fixed spec. This file is the living execution tracker and changes as work lands.

This is a living document. It splits the Blueprint's canonical release roadmap (`TraceX_Blueprint/08-delivery.md`) into stages and records what is actually done in each. The Blueprint stays the source of truth for scope and gates. If this file disagrees with the Blueprint, this file is wrong and gets fixed.

## How to read this

Status values:

- **Done**: the stage's gate items are built, and every remaining gap is written down in this file as an accepted gap or an open decision.
- **In progress**: real work exists, but at least one gate item is neither built nor recorded as an accepted gap.
- **Not started**: nothing built for it.

Rules this document follows:

- **Stage 0 (foundation) is Done. R1 is closed as a stage and was not released (5 Dec 2026): R1.1 to R1.6 closed with it, and R1.7 closed without its seven-arm pilot, security regression pass, release gate or hosting-dependent items. Every remaining R1 item is carried by R2, listed in order at the start of the R2 section, and the closure record is `docs/releases/r1-release-manifest.md` section 0. R2 to R6 are Not started.**
- **Attribution rule: everything built so far belongs to stage zero.** That includes code that looks like release work (projects, uploads, scans, findings, evidence, report, model connections, the web screens, the one analyser rule). It is stage zero scope, it is not counted against any release stage, and no note about it appears under R1 to R6. Release stages start clean, and each one replaces or extends that work when it gets there. The inventory is in `docs/foundation/r1-boundary.md`.
- **Stage zero is our own addition.** It covers and extends the Blueprint's P1 foundation package. The Blueprint files are referenced, never rewritten: the Blueprint stays the spec, this file stays the tracker.
- "Written" and "tested" are kept apart. A test result is only counted when it was observed.
- No release is claimed before the previous release's cumulative gate has passed. Foundation is not a release.
- Merged and tested work is what moves a stage forward. Stage zero is on `main` (pull requests #1 to #5); the R1 work below counts only once its pull request is merged, and a stage is Done only when its gate evidence is merged.
- No dates, owners or team assignments appear here. The Blueprint states that none are assumed.

## Summary

| Stage group | Stages | Status |
|---|---|---|
| Stage 0: Foundation (not a release) | 1 | Done |
| R1 / v0.1 Hybrid Security MVP | 7 | Closed as a stage, not released (remainder in R2) |
| R2 / v0.2 API Security | 2 | Not started |
| R3 / v0.3 Contextual Intelligence | 3 | Not started |
| R4 / v0.4 Vulnerability Lifecycle | 4 | Not started |
| R5 / v0.5 Authorized Dynamic Security | 3 | Not started |
| R6 / v1.0 Integrated Security Platform | 4 | Not started |

Stage counts are chosen per release from its size and content. They are not fixed quotas.

## All stages at a glance

| Stage | Name | Blueprint package | Status |
|---|---|---|---|
| 0 | Foundation (not a release) | P1 | Done |
| R1.1 | Private web app, accounts and uploads | P2 | Closed with R1 |
| R1.2 | Deterministic source pipeline | P3 | Closed with R1 |
| R1.3 | Model gateway and bring-your-own-key | P4 | Closed with R1 |
| R1.4 | Evaluation corpus and rules-only baseline | B1, B2 | Closed with R1 |
| R1.5 | Controlled specialists and activity | P5 | Closed with R1 |
| R1.6 | GitHub read-only intake | G1 | Closed with R1 (installations contract and pinned-commit intake with ZIP parity built and tested offline; web screens for the intake, the scan's model choice and the code-sharing setting built (#129, #131, #133) and tested against a mocked and a local real API, not against real GitHub) |
| R1.7 | Hardening, pilot and release gate | Q1, B3 | Closed with R1 and did not pass its gate (bounded parallel static analysis merged; B7 frontend regression complete for the Chromium scope; the seven-arm pilot, the release gate and every hosting-dependent item did not run) |
| R2.1 | OpenAPI and supplied evidence intake | E1 | Not started |
| R2.2 | Contract checks, provenance and gate | E1 | Not started |
| R3.1 | Policy input and verified links | P6 | Not started |
| R3.2 | Ask TraceX | T1 | Not started |
| R3.3 | Cross-artifact evaluation and gate | P6 | Not started |
| R4.1 | Review history and dispositions | C1 | Not started |
| R4.2 | Notifications and exports | C1 | Not started |
| R4.3 | Patch preview and recheck | F1 | Not started |
| R4.4 | Approved GitHub fix PR and gate | F2 | Not started |
| R5.1 | Target grant and isolated lab runner | D1 | Not started |
| R5.2 | Scope, expiry and stop verification | D1 | Not started |
| R5.3 | Bounded live review and lab cohort | D2 | Not started |
| R6.1 | Schedules and advisory refresh | M1 | Not started |
| R6.2 | Team collaboration and roles | TM1 | Not started |
| R6.3 | Language and provider expansion | X1 | Not started |
| R6.4 | Operational maturity and final gate | O1 | Not started |

## Evidence basis for the current status

- Commit SHAs cited in this file and in the other docs from before 4 Dec 2026 refer to the pre-rewrite history: `main` was rewritten on 4 Dec 2026, so the same content now carries different SHAs. Read a cited SHA as the tree it names, and prefer the pull request number and the CI run id, which still resolve.
- Source: `main`, 4 Dec 2026. The foundation work (pull requests #1 to #5) and every R1 pull request listed below are merged; none is open.
- CI (GitHub Actions) run 47343729314 on 4 Dec 2026: all eight jobs green (`backend`, `web`, `web-e2e`, `web-e2e-real`, `evaluation`, `isolation`, `docker`, `migration-rollback`). The run's commit is no longer reachable on `main` (see the note above); the run id still resolves it.
- Checks re-run for this refresh on a fresh checkout of the same tree: ruff, the OpenAPI export check, the authorization matrix check, `scripts/version_manifest.py`, `scripts/rules_manifest.py --check` and `scripts/advisory_snapshot.py` (all clean); the web vitest suite ran 30 of its 34 tests, because the four axe accessibility tests could not load `axe-core` in that environment (those tests were later removed, on 4 Dec 2026, by Ibrahim Hamdy's decision). Backend and browser suites are counted from CI, not from that environment.
- Earlier runs on the foundation branch (1 Dec 2026: backend 93 tests, web 20, mypy on 62 source files) are history and are no longer the basis of any figure below.
- Earlier failures are recorded honestly rather than dropped: a CI setup issue, since fixed, and one unexplained Semgrep end-to-end flake (see Stage 0, accepted gaps).
- Everything below that says "tested" refers to the CI runs and checks above or to the test named beside it. Anything not in that list is "written" or "not done".
- R1.1 A3 and A4 (ADR-027, ADR-028) merged in pull request #12 on `r1-1/a3-a4-purge-and-upload-hardening`, with the migration
  renumbered to 0005 because A2's idempotency migration landed as 0004 first: verified by running the full backend suite on real
  PostgreSQL (pgserver) with the pinned Semgrep installed, ruff, mypy strict, the OpenAPI export check and the version manifest
  check. The purge test shows the rows and objects removed and the old report answering 404; the upload tests cover one negative
  case per rejection.

---

## Stage 0: Foundation (Blueprint package P1) - Done

Purpose: prove the design can run before building releases on it. Per Blueprint, Foundation P1 is not a release.

Gate (from Blueprint): spikes, exact versions, contracts, schema, licence and isolation decisions; positive and clean fixtures, host isolation, generated frontend types, approved numeric limits, dataset feasibility.

Status: Done. The gate items are built and verified where verification is possible on this host, and everything still missing is written down below as an accepted gap or an open decision. The foundation branch is merged (pull requests #1 to #5).

Stage zero is our own addition: it covers and extends the Blueprint's P1 foundation package, and everything built in this repository so far is stage zero scope. That includes the reference spike described next, which is deliberately minimal and is **not** finished release work.

Stage zero scope: the reference spike

The foundation needed a thin working slice through every layer to prove its acceptance criteria. It exists, it is stage zero work, it is not deleted, and it is not counted against R1 to R6. Its files carry a `REFERENCE SPIKE` comment and the full inventory is in `docs/foundation/r1-boundary.md`.

- Projects, assets, uploads, scans, findings, evidence, JSON export and model connections: `backend/src/tracex/api/routes_projects.py`, `routes_uploads.py`, `routes_scans.py`, `routes_extra.py`.
- Pipeline and worker: `backend/src/tracex/modules/reviews/pipeline.py`, `backend/src/tracex/worker/main.py`.
- One analyser rule: Express session cookie with `secure: false` (CWE-614), in `rules/configuration/`.
- Four web screens: home with sign-in, project list and create, project overview, model-connection settings.
- Evaluation harness with a benchmark wired in, a committed 14-case subset that runs in about 90 seconds without the 2.9 GB download, and 40 of 223 cases scanned.

Done (tested at the foundation, the counts below are the foundation's; the schema is larger now):

- Physical database schema (the R1 shape), 42 tables at the foundation, frozen migrations 0001 to 0003, immutability triggers, migration tests. The schema on `main` is 47 tables and migrations 0001 to 0021.
- Authentication and sessions: email and password with argon2id, lockout after repeated failures, generic failure responses, session rotation, CSRF and Origin checks, cross-account access returns 404, audit of denials (ADR-015). This deliberately replaces the Blueprint's OIDC; the deviation and its cost are recorded in ADR-015.
- Password reset tokens: SHA-256 hashed at rest, 30 minutes, single use, delivered over SMTP (ADR-021) or, in development only, the server log; the app refuses to start outside development without a relay.
- Bubblewrap analysis sandbox with negative tests. The runner never reports success when the sandbox or the declared output is missing.
- Durable job leases with fencing.
- Tool, capability, rule and weakness registry with dangling-reference checks.
- ZIP validation, deterministic snapshots, immutable local object store, secret store, log redaction, rate limiter (in-process at the time; PostgreSQL-backed since R1.1, ADR-016).
- End-to-end worker spike: ZIP, sandboxed Semgrep, evidence, finding, coverage, report.
- Pinned Python and npm lockfiles, version and licence manifest with drift check, Semgrep and rule-pack licence records in `configs/licence-policy.json`.
- OpenAPI contract export with a drift test, generated TypeScript types.
- Numeric limits decided and recorded (ADR-016); they remain unmeasured until a pilot.
- Evaluation harness wired to a real public benchmark: the OpenSSF CVE Benchmark is vendored (MIT, pinned commit), 218 of its 223 sources fetched, and the first 40 of 223 cases scanned with Semgrep 1.187.0 (and the committed 14-case subset rescanned on both sides of every case). That run produced 0 findings and covered 0 of the cases' weakness classes. The measurement is honest and the report is archived; it is not a feasibility claim for the corpus.
- CI enforcing ruff, mypy strict, backend tests, isolation and evaluation jobs, Semgrep installed so the e2e test runs, and a Docker job that builds both images, brings the stack up, smoke-tests it over HTTP, stops it, starts it again and checks the data survived: verified in CI on 1 Dec 2026 (run 17): the job builds both images, brings the stack up, smoke-tests it over HTTP through the web container, stops it, starts it again and confirms the data survived.
- Architecture decision records ADR-001 to ADR-021, a known-gaps file and `docs/foundation/r1-boundary.md`.
- HTTP API on the Blueprint paths (`/v1`, `/auth`) with the contract shapes CTR-001 to CTR-010 (ADR-014).
- Local run path: `compose.yaml`, the backend and web Dockerfiles, root `start.ps1` / `stop.ps1` (PowerShell) and `start.sh` / `stop.sh` (shell), with `docs/foundation/docker.md` saying what each script does to the data.
- The reference spike is labelled as a spike in code and in the docs, so it cannot be mistaken for finished release work.

Written but not verified on this host:

- The PowerShell scripts. They have not been run on Windows, so their behaviour on Windows is unverified. The shell scripts and the compose stack are exercised on Linux in CI.
- Rootless OCI isolation on a production host. A rootless Podman backend exists (ADR-040) and its isolation suite and a real Semgrep scan pass in CI on a GitHub-hosted Linux runner; it has not run anywhere else. gVisor and Firecracker are not built (they need a dedicated host, which costs money).
- Verification of isolation on the actual dedicated analyzer host. Sequenced after hosting (ADR-018), which is the last step; not verified until then.

Accepted gaps and open decisions (each is a recorded decision, not an oversight):

- Offline OSV-Scanner mode. Semgrep was the only registered tool at the foundation. Built in R1.2 (C3, C4).
- Licence decisions: psycopg (LGPL-3.0) accepted on 2026-12-02 (ADR-012), re-review before any distribution; pgserver declares no licence (test-only). Open.
- Numeric limits are decided but unmeasured (ADR-016). They get revised by ADR before the pilot.
- Framework scope (ADR-017) decided 2026-12-02: Express only. Deletion in the privacy requirements (ADR-019) decided 2026-12-02: 48-hour restore window, then permanent deletion; the rest of ADR-019 is open. Hosting and cost (ADR-018) is the last step of the work, after everything else; the pilot against a hosted analyser, Docker-host verification and isolation verification on the dedicated host are sequenced after it and remain unverified.
- Dataset feasibility is measured but not yet favourable: the rules cover none of the scanned cases' weakness classes. Recorded, not hidden.
- At the foundation the review worker ran static analysis only. A scan can now opt in to a model connection (ADR-037, R1.3 and R1.6).
- Blueprint contract gaps: the upload content PUT step is an addition the Blueprint does not list. Idempotency-Key is enforced on every side-effect mutation (ADR-026); its records expire after seven days (ADR-034).
- Concurrency tests now cover the upload content PUT, project delete and model-connection delete races (`docs/foundation/known-gaps.md`). The rate limiter keeps its counters in PostgreSQL (ADR-016).
- One unexplained CI flake remains on record: the two real-Semgrep end-to-end tests failed once with an unexpected tool exit code, then passed on re-run with identical code. Stderr is logged now, so a repeat would be diagnosable; the cause is still unknown.

Exit condition for this stage: every gap above is either completed or recorded as an explicit accepted decision, and the branch is reviewed and merged. Both are done.

---

## R1 / v0.1: Hybrid Security MVP (7 stages) - closed as a stage on 5 Dec 2026, not released

Scope (Blueprint): private React UI, ZIP and GitHub read-only intake, JS/TS Express/npm, code inventory, tools, specialists, evidence and risk, JSON export, BYOK.
Release gate: end-to-end source pilot of HM on 10 declared holdout cases and R on all 24, 1 repeat, point estimate only; isolation and parity. Changed 5 Dec 2026 from the seven-arm pilot, which moves to a later stage with its own gate (`TraceX_Blueprint/08-delivery.md`).
Out of scope for R1: URL and OpenAPI assets, policies, history, PDF, patch preview and PRs, live target requests.

**Review governance (A7).** Standing arrangement from 3 Dec 2026: every pull request on this repository is reviewed before merge by the dedicated review agent, which merges only when all eight CI jobs are green (a pull request shows 14 check runs: `backend` is an aggregate over `backend-static` and four `backend-tests` shards, and `image-scan` is report-only and not part of the eight; `backend`, `web`, `web-e2e`, `web-e2e-real`, `evaluation`, `isolation`, `docker`, `migration-rollback`) and keeps the author of the commit. The tech lead does not review or merge other owners' pull requests; the review agent does. Dependency and licence decisions are logged as they happen in [licence-decisions.md](foundation/licence-decisions.md), with the date, the reasoning and what would reopen each one; `python scripts/version_manifest.py` fails the build when a licence is neither allowed nor recorded.

Recorded honestly: pull requests merged before 3 Dec 2026 were merged by their own authors with no review. None of them carries an approving review, a review comment or an inline comment; four comments exist in total (#6, #7, #15, #12). Reviews begin with #31 and #32 on 3 Dec 2026. This note changes nothing about what those pull requests landed, which is recorded under each stage below.

Every stage in R1 starts clean: nothing built during stage zero is counted here, and no stage-zero work is listed under these headings.

### R1.1 Private web app, accounts and uploads (P2) - closed with R1

Scope: private web app, accounts, project and asset lifecycle, uploads, report and scan screens, cursor pagination, Idempotency-Key on every side-effect mutation, accessibility to WCAG 2.2 AA with automation, route reload and session-expiry behaviour, accessible forms and mobile drawer, Playwright E2E, project purge job, sidebar and project switching.

Status: **Closed with R1 on 5 Dec 2026.** A1 to A6 (owner 1) and B1 to B6 (owner 2) are merged. A7 (review governance) runs until R1 closes, A8 is a draft skeleton (re-measured at `9d32d5e`; every R1.7, R1.3 and owner value is still a placeholder), and B7 (the frontend regression pass) was held until R1.7 opened; it was allowed to start on 4 Dec 2026 (decided by Ibrahim Hamdy and main) and is complete for the Chromium scope.

Done (merged, tested locally):
- A1, cursor pagination (ADR-022), merged in pull request #8: every list endpoint (projects, assets, artifacts, scans, findings, evidence, model connections) takes `limit` and `cursor` and returns `items` and `next_cursor`. Keyset paging on `(created_at, id)`, and on `(weakness_id, finding_id, occurrence_id)` for findings, so a walk has no gaps or repeats while rows arrive or share a timestamp. The cursor is opaque, HMAC-signed and bound to its list and owner; a tampered, foreign or cross-list cursor is `400 invalid_cursor`. `limit` below 1 is 422, above 200 is clamped. New `GET /v1/projects/{project_id}/scans/{scan_id}/evidence` list. The OpenAPI contract and the generated TypeScript types are regenerated, and the web client type follows. Tested by `backend/tests/test_pagination.py`.
- A5, authorization matrix, merged in pull request #11: every route carries a declared row in `backend/src/tracex/security/authz_matrix.py` (access, scope, purpose, whether Origin and CSRF are required), the generated document `docs/security/authorization-matrix.md`, and a drift test that fails both when a route has no row and when a row has no route. `backend/tests/test_authorization_matrix.py` exercises every row: cross-account access returns 404 and is indistinguishable from a missing object, CSRF and Origin denials on every mutation, an invalid or expired session rejected on every account route, and reads stable on reload. The rate limiter was left in process at that point; it moved to PostgreSQL afterwards (see below).
- A2, Idempotency-Key on every side-effect mutation (ADR-026), merged in pull request #15: project create, rename and delete; upload intent, content PUT and finalize; scan create and cancel; model connection create, rotate and delete. One `idempotency_records` table (migration 0004) holds a keyed payload digest and the first response per (account, action, scope, key); a retry with the same key and payload replays it with `Idempotency-Replayed: true`, a different payload under the same key is a 409, a failed attempt leaves the key unused, and concurrent retries serialise on a transaction-scoped advisory lock. Scan creation moves onto the shared mechanism, so its replay is now 202 with the same body instead of 200 with `replayed: true`. `POST /v1/model-connections/{id}/rotate` is new, because A2 names rotation and no route existed. Records have no expiry yet; that belongs to the purge job (A3) and the retention decision (ADR-019). Records now expire after `idempotency_record_ttl_seconds` (7 days, ADR-034): the maintenance pass deletes them, account-scoped and project-scoped alike, so the table no longer grows with every distinct key.
- A3, project purge job (ADR-027, migration 0005), merged in pull request #12: `modules/projects/purge.py` removes a deleted project's stored objects and then its rows children-first, writes a `project.purge` audit entry and deletes the project row; one pass per invocation with `python -m tracex.worker.purge`. Deleting a project also cancels its queued and leased jobs and its non-terminal runs. Immutable tables accept a delete only inside a transaction that sets `tracex.purge_project` to that project's id, and audit and security events keep their rows with the project reference cleared. The project's Idempotency-Key records go with it (they name the project with `ON DELETE RESTRICT`). New limit `project_purge_grace_seconds` (24 h; raised to 48 h by the ADR-019 decision below). Nothing schedules the job yet: `compose.yaml` has no entry that calls it, recorded as a follow-up rather than hidden. The purge is now scheduled: the `maintenance` service in `compose.yaml` runs a pass every 15 minutes by default (ADR-034), so the 48-hour window is followed by an actual purge rather than by an operator reminder.
- A4, upload finalize hardening (ADR-028, migration 0005), merged in pull request #12: the digest and size are recomputed from the stored object version instead of trusted from the intent, every rejection closes the intent with an `upload.reject` reason code, an intent from another project or account answers 404, and identical bytes are stored once per project and reused. `artifact_versions` is unique per artifact instead of per project. An abandoned upload is swept at its TTL: the maintenance pass marks the intent `expired` and deletes the bytes nothing else references (ADR-034).
  Observed on 2 Dec 2026 at the head of pull request #12 merged with `main`: backend 393+ passed, 0 skipped with the pinned Semgrep installed, including 30 new tests in `backend/tests/test_project_purge.py` and `backend/tests/test_upload_hardening.py`; ruff clean, mypy strict clean, `export_openapi.py --check` clean, version manifest check clean.

- A6, status, report and export contracts (ADR-029), merged in pull request #17: one public run state across the API, three stages visible from creation with safe reason codes, report `report-1` with coverage and evidence, and a JSON export (`tracex-export-2`) built only from the stored report with a digest check. Web half (status and report screens) is owner 2's.

Decisions and follow-ups recorded on 2 Dec 2026 (merged in pull request #19):
- Privacy (ADR-019), deletion decided: 48-hour restore window, then permanent deletion of code, stored objects and reports. `project_purge_grace_seconds` is 48 h; `POST /v1/projects/{project_id}/restore` (matrix row added, migration-free) returns a deleting project to active inside the window, `410 restore_window_closed` after it, `404` once purged. Tests in `backend/tests/test_project_restore.py`. The rest of ADR-019 stays open.
- Framework scope (ADR-017) decided: Express only for R1. Coverage records mark every other detected framework `unsupported` and make the run partial (`framework:<name>`), tested through the real pipeline.
- Hosting and cost (ADR-018) placed last in the sequence, after everything else; its questions stay open and nothing now in progress waits on it. Sequenced after it, and not verified until then: the pilot against a hosted analyser, Docker-host verification, isolation verification on the dedicated host.
- psycopg LGPL-3.0 accepted (ADR-012): unmodified separate library, service not distributed; re-review before any distribution. `configs/licence-policy.json` exception closed.
- Rate limiter (ADR-016): counters moved to PostgreSQL (migration 0006, `rate_limit_buckets`), shared by every process, fails closed. Chosen over an in-process limiter with a worker-count guard because such a guard cannot see a second instance. Tests in `backend/tests/test_rate_limit_postgres.py`.

- The web half, B1 to B6 (owner 2), merged in pull requests #90, #94, #95, #97, #98 and #100:
  - B1, shell and project switching (#90): a token layer and primitives under `apps/web/src/styles/index.css` and `apps/web/src/components/ui`; the app shell with a navigation rail and recent projects, a mobile drawer on the native dialog element with a trapped focus, Escape and focus return, a skip link and one main landmark; the Cmd/Ctrl+K project switcher with arrow keys; the projects screen with lifecycle state chips and empty states, and the create-project form.
  - B2, upload and scan screens (#94): the real three-step upload contract (intent, content PUT, finalize) with an Idempotency-Key, the SHA-256 digest computed in the browser, ZIP validation, an upload panel with real progress and per-step errors; the project workspace with snapshots and scan history; the scan screen with the three stages, cancel, and polling that stops when a run can no longer change.
  - B3, report screen (#95): evidence cards with severity, confidence and Needs Review, coverage counts and records, not-applicable and exclusions, limitations and the partial flag, all read from the stored `report-1` body, plus the download of the stored `tracex-export-2` document and the link from a finished scan.
  - B4, model connection settings (#97): connection form with a write-only key field, verification state, rotate and delete. A real-provider verification was run on 4 Dec 2026 by the team and reported here rather than repeated: provider `openrouter`, model `openai/gpt-5.4-mini`, create answered 201 `pending_verification` with no key echoed, verify answered 200 `ready` at 09:59:34 Africa/Cairo in 205 ms (56 ms on a repeat) with no error code, and the live gateway suite ran with a key supplied, 3 passed and 9 skipped. What that proves is the credential and the provider call: verification sends no prompt and no code, the connection's capability field is empty, and the model list comes from the curated selector rather than a provider listing. No key material, provider response bodies or run ids are kept in the repository, so the evidence is the team's report.
  - B5, accessibility to WCAG 2.2 AA (#98, #111): the manual audit (the axe checks it added in the unit suite were removed on 4 Dec 2026 by Ibrahim Hamdy's decision), recorded in `docs/foundation/web-accessibility-audit.md` covering all six screens in both colour schemes. Measured from the rendered page: dark foreground 14.47:1 at worst and subtle text 4.63:1; light foreground 16.44:1 and subtle text 5.05:1; control borders 3.12:1 dark and 3.42:1 light; focus visible on every control and not obscured by the header; drawer focus in and out; reflow with no horizontal scroll at 640px and 320px; 24px hit areas; error identification and the switcher's combobox contract. The audit found and fixed five defects: two light-mode colours under 4.5:1, control borders at 1.3:1, the report screen scrolling sideways at 320px, and a 16px hit area on breadcrumbs and the sign-in switches.
  - B6, Playwright (#100): seven journeys in `apps/web/e2e/journeys.spec.ts`, run in their own `web-e2e` CI job.
  - B6, five journeys against a real backend (#113): `apps/web/e2e/real/journeys.real.spec.ts`, run by `npm run test:e2e:real` in its own `web-e2e-real` CI job, which starts PostgreSQL, runs the migrations, starts the API and one worker with the pinned Semgrep and OSV-Scanner, then drives the browser. Covered: sign-in to the projects screen, creating a project and reaching its workspace, an archive uploaded through intent, content and finalize and then scanned by the worker until the report it produced opens, the coverage records and the stored `tracex-export-2` export of that report matching the screen, a reload returning the same stored report, an expired session returning to sign-in, and a non-ZIP archive rejected before upload. Verified in CI on commit `967da4d`: 5 passed.
  Verified on the merged tree at the 4 Dec 2026 head: 34 vitest tests (30 ran in one environment and the 4 axe tests needed `axe-core`; those axe tests were removed on 4 Dec 2026 by Ibrahim Hamdy's decision), seven Playwright journeys, `tsc` and `eslint` clean, the production build passing, and every CI job green including `web-e2e`. The suite is larger now: 12 unit test files with 89 test cases and seven mocked journeys, counted in the source.
B7, the R1.7 frontend regression pass, is complete for the Chromium scope (4 Dec 2026). Ibrahim Hamdy decided that B7 is scoped to Chromium (Chrome and Edge) only; Edge is covered by the Chromium engine, and a physical phone, WebKit, Firefox and a screen reader are out of scope by that decision, which is a scope decision and not a pass. The real-model journey ran twice with the free nemotron model through the development-only no-ZDR path: run 1 was hollow (all 3 calls rate limited), run 2 answered 5 calls of which 1 was malformed, and the shipped zero-data-retention policy is not proven (`docs/foundation/web-regression-checklist.md`, `docs/foundation/live-runs/2026-12-04-real-model-journey-notes.md`). Reviewer sign-off on the checklist is recorded for the Chromium scope (5 Dec 2026) as an automated review by the agent, not a human review.

### R1.2 Deterministic source pipeline (P3) - closed with R1

Scope: code index (symbols, routes, unknown edges, parser errors), deterministic analysis tools, evidence, findings, coverage, risk scoring, capability registry applied to real inapplicable-check exclusions, offline dependency scanning (OSV), more than one tool, rule packs for JS/TS Express/npm beyond the single test rule, stable finding identities across runs, ignored-repository-scanner-settings test, experimental redacted secret findings only if licence, redaction and quality gates pass.

Status: **Closed with R1 on 5 Dec 2026.** Every task in the scope is merged or recorded: C1 to C7 are merged and C8 is closed as a deferral and secret findings are out of R1 scope, moved to X1 (ADR-025 amendment, 4 Dec 2026). What stays open is precision on code in general and the limits listed under "Not done" below. The stage is not marked Done until those are accepted as out of scope for R1.2.

Done (merged, tested locally):
- C1, code index (TRX-24, ADR-023): every snapshot file gets a parse state and a reason; symbols carry exact spans; static imports, Express routes and middleware on known router objects, and handler and mount edges are extracted; anything that cannot be tied to a symbol inside the snapshot is stored as an unresolved edge with a reason (dynamic specifier, alias path, target missing, computed route path, unknown handler); parser errors are recorded and listed in the report limitations; customer code is never executed. Stored in `indexed_files`, `indexed_symbols` and `code_edges`, summarised in the report, and bounded by `code_index_max_file_bytes`.
- C5, findings, coverage and risk (ADR-024, ADR-030): stable finding identity v2 built from the weakness, the file, the enclosing code unit and an ordinal, so a shifted line or a second tool does not change a finding's identity; overlapping observations of one weakness in one file merge into one candidate carrying all their evidence, while distinct root causes stay separate; rule-based risk policy `risk-policy-1` with severity from the reviewed weakness record and priority per Blueprint 05; coverage computed in `modules/reviews/coverage.py`, where a capability with no eligible file is `not_applicable` and no longer makes a run partial. The rest of C5 is merged too (ADR-030, `risk-policy-2`): pinned CISA KEV and FIRST EPSS signals in `knowledge/advisories/exploit-signals/SIGNALS.json` (offline, verified by `scripts/exploit_signals.py verify`) that can raise the risk of a finding that already matched an advisory, an owner override (`PUT /v1/projects/{project_id}/findings/{finding_id}/override`, append-only in the database) and cross-run finding states, where a finding the pinned checks no longer see is `not_observed` and not "fixed". Exposure escalation is built (ADR-036, `risk-policy-3`): the asset owner declares the asset's exposure and business criticality, and a validated finding on an asset declared internet-exposed and critical moves one band, with the declaration and the original priority kept in the rationale.
- C7, deterministic parity: `backend/tests/test_fixture_suite.py` runs the positive and the clean fixture of every registered capability through the real pipeline and runs each case twice in two separate databases, comparing the report with only the per-run ids removed. A missing Semgrep or bubblewrap fails the suite under `CI=true` or `TRACEX_REQUIRE_SEMGREP=1` instead of skipping.
- C8, secret findings: recorded as deferred in ADR-025 with the gate that would have to pass first. Out of R1 scope and moved to X1 by the ADR-025 amendment of 4 Dec 2026 (accepted by Ibrahim Hamdy, delegated); the four conditions to reopen are kept. Nothing in R1 claims secret scanning.
  Observed on 2 Dec 2026 at the branch head after merging `main`: backend 139 passed, 0 skipped, with the pinned Semgrep 1.187.0 installed so the real end-to-end tests ran; ruff clean, mypy strict clean, OpenAPI export check and version manifest check clean; a 382-case lexer fuzz pass raised no exception. GitHub Actions runs were not available at that moment (an account minutes limit); later runs on `main` are green, for example run 46897514844.
- C2, Express rule packs and manifests, merged in pull request #10: three rules next to WK-001 (WK-014 `httpOnly: false`, WK-015 `errorhandler` with no condition, WK-016 `cors` with `origin: true` and `credentials: true`), each with a weakness record, a capability pinned to Semgrep 1.187.0, JavaScript and TypeScript positive fixtures and a clean fixture; a pack manifest of file digests and rule ids checked by `scripts/rules_manifest.py --check`; the registry rejects digest mismatches, unlisted or missing rule files, duplicate ids, tool-version pin mismatches, missing fixtures, one-way weakness/capability/rule references and unknown support states; `capability_digest` and `pack_digest` include the tool version, and the pack digest is the tool run's `config_digest`. All four checks stay `experimental`. Detection quality on real code is measured on `evaluation/datasets/express-config-corpus/`: 88 pinned repositories, 44 labelled instances. On the post-fix rules (`evaluation/reports/express-config-corpus-semgrep-1.187.0-after-r1-2-rule-fixes.json`) recall is 0.82 (WK-001, 9 of 11), 1.0 on 2 labels (WK-014), 1.0 (WK-015, 18 of 18) and 0.846 (WK-016, 11 of 13) with one WK-016 false positive, so precision is 0.917, all with wide intervals. The first, pre-fix run (`evaluation/reports/express-config-corpus-semgrep-1.187.0.json`) recorded 0.82, 1.0, 0.722 (13 of 18) and 0.846 with no false positive. Named misses: `import * as errorHandler` (closed by the fixes), session options in a separate object or file, `cors(options)` in a variable. `PROVENANCE.md` holds both tables.
- C6, applicability and exclusions on real fixtures, merged in pull request #10: a check is `not_applicable`, with a stable reason code, when its package is neither declared in a `package.json` nor imported by a source file; `node_modules` and `*.min.js` are excluded with their own reason codes; the plan names the tool's targets explicitly, so a `.semgrepignore` or a `nosemgrep` comment in the uploaded repository cannot change the outcome, which `backend/tests/test_rule_packs_e2e.py` checks against real Semgrep. Coverage takes the plan, so exclusions and framework applicability show up as coverage states and exclusions in the report rather than as silence.
- C3 and C4, second tool and offline dependency scan, merged in pull request #16: offline dependency scanning with OSV-Scanner against a pinned advisory snapshot, npm lockfile v1/v2/v3 inventory, dependency task skipped with a reason when no lockfile exists, stable dependency finding identities, a normalizer per tool, a second tool (internal reviewed checks), isolation negative tests. Follow-ups merged since: yarn.lock (classic and Berry) and pnpm-lock.yaml (v5 to v9) are inventoried too, with real-tool fixtures, and the snapshot is no longer a 10-record seed: it now holds every reviewed npm advisory in the OSV export (7,844 GHSA records covering 3,778 packages on 2026-12-04, up from 531 records for 80 packages), which is still not the whole export because malware and unreviewed records are excluded, so a clean result means no match in that snapshot. See `docs/foundation/dependency-scan.md`.

- C6 follow-up, npm checks beyond Express, merged in pull request #24: three more reviewed checks in the internal-checks tool, WK-017 (a dependency from a git, URL, path or shorthand source), WK-018 (a lockfile that resolves over http or git) and WK-019 (an `.npmrc` with strict-ssl off or a plain-http registry), each with a weakness record, a capability, positive and clean fixtures and coverage. That makes ten checks, all `experimental`.

Not done: redacted secret findings (out of R1 scope, moved to X1, ADR-025); precision of the checks on code in general (the four configuration rules are measured on the Express corpus, see C2; the npm checks are measured on the same corpus in `NPM-CHECKS.md` and on 124 real `.npmrc` files in `NPMRC-REAL-FILES.md`, then on a second, licence- and activity-filtered batch of 142 real `.npmrc` files at pinned commits in [npmrc-real-batch-2.md](foundation/npmrc-real-batch-2.md) (92 findings, 92 of 92 an active setting of a condition the check names); the dependency matches are compared with the advisory ranges and the npm registry in `DEPENDENCY-MATCHES.md`; those corpora were chosen by code search, so they measure the condition a check names, not how often it fires on ordinary code; exposure escalation is a rule over a declaration, not a detection, and has no precision to measure; all ten checks stay `experimental`); the full advisory database (the snapshot is every reviewed npm advisory, 7,844 records covering 3,778 packages, but still not the malware or unreviewed records); a formal EPSS licence text (none exists; use rests on FIRST's stated free-use-with-attribution policy, accepted on 2 Dec 2026 in `docs/foundation/licence-decisions.md`). The R1.4 holdout is spent for WK-015 and WK-016: a gated hybrid run needs a new untouched reserve (new repositories, blind second-reader labels, a new split version) and a rules-only baseline on the post-fix rules, with the thresholds not lowered (`docs/foundation/evaluation-protocol.md`).

### R1.3 Model gateway and bring-your-own-key (P4) - closed with R1

Scope: model gateway, real provider adapters, key verification against a real provider, model selector and profiles, budget enforcement, bring-your-own-key storage rules, invalid and revoked key tests, malformed response and rate limit tests against real behaviour.
Implemented: [model gateway, provider adapters, connection verification and shared review budgets](foundation/model-gateway.md). The call limit counts generations and the token limit binds at realistic prompt sizes; retries release a definitive rejection's (4xx other than 408) reservation and keep it for a timeout, 408 or 5xx; a failed logical request can be retried with the same id; a key without access to the catalogue model is `model_not_available`; when a usage sink is supplied, the gateway writes one `model_usage` row per dispatched provider call with the tokens it charged, the reported usage and, when the catalogue carries prices, its cost. A scan that opts in to a model connection supplies the sink (ADR-037), so `model_usage` rows are written for the calls such a scan makes. Real-provider tests are kept in `backend/tests/test_model_gateway_live.py` and skip without a key. Live key verification: reported done by the team on 2 Dec 2026, according to the project owner, and again on 4 Dec 2026 with the details under B4 above; the repository keeps no evidence of either beyond the reports. D4 adds the outage behaviour at the model layer: one logical request dispatches at most three generation attempts inside its deadline, only retryable errors are retried, an outage is answered with a marked static fallback (reason, safe message, degraded flag, model calls and charged tokens) instead of an empty result, a failure that is the caller's or ours to fix (a rejected key, a bad request, a missing model, an exhausted budget, a local fault) never falls back, except a budget this request drained itself with the reservations it kept for its own outage, which ends as that outage, while a provider outage (unavailable, timeout, rate limit after retries, an expired deadline) does, 429 and 5xx included, and a cancel abandons the request, returns during a backoff and never retries in the background. The review pipeline records a unit's fallback in its report and status. Pending: AWS Secrets Manager verification, and a scan that sends source code to a model (the 4 Dec 2026 journey ran end to end with real calls and code sharing off). The real-provider tests ran once with a key on 4 Dec 2026 (3 passed, 9 skipped, as reported by the team). R1.3 is not Done.

### R1.4 Evaluation corpus and rules-only baseline (B1, B2) - closed with R1

Scope: independent corpus, frozen development and holdout split, licence records for every dataset used, adjudication protocol, a real rules-only baseline, thresholds approved before any hybrid tuning, archived raw measurements.
Done (#122): frozen 64/24 development/holdout split of the Express corpus with tests, the rules-only baseline re-aggregated per half, licence counts, the adjudication protocol and proposed thresholds (`docs/foundation/evaluation-protocol.md`). Thresholds approved 2026-12-04 under the owner's delegation. Also done (4 Dec 2026): the holdout is recorded as spent for WK-015 and WK-016 (`holdout-spent.json`), the rules-only run after the R1.2 fixes is aggregated per half, and an untouched reserve of 100 pinned MIT repositories is selected, with no label (`docs/foundation/evaluation-reserve.md`). Also done (4 Dec 2026, later the same day): the reserve is labelled and frozen (`reserve-labels.json`, two AI readers and an AI adjudicator, `docs/foundation/reserve-labels-ai.md`). The labels are AI-produced, not human, and they hold 4 labelled lines in 2 of the 100 repositories (2 distinct instances), so the reserve is far short of the ~18 positives the gates need and more repositories are required before a gated run. Not done: the rules-only run on the reserve, and any hybrid run; the hybrid run waits for more positives, a model run on Zeinab's or Ibrahim's side and for the owner.

### R1.5 Controlled specialists and activity (P5) - closed with R1

Scope: specialist profiles, conditional reviewer, validation, persisted activity and checkpoints, static fallback, bounded model calls (12 calls and 24,000 tokens as provisional limits), partial recovery. Depends on R1.2, R1.3 and R1.4.
D5 (specialist profiles, conditional reviewer, validation stage; TRX-05, TRX-18): implemented and merged on the combined R1.5 tree with D6 and D7; see ADR-031. Reachable only through an injected seam. Depends on R1.2 and R1.4: the evidence model is used as it exists. The R1.4 corpus, frozen split and thresholds exist now (#122), but no specialist has been measured against them.
D7 (redaction and scope tests): built and tested, ADR-033. The redacting log handler is now installed in the API, the worker and the purge command, the gateway scrubs the key and the in-flight prompt from logs, metric labels cannot carry content, and `intelligence/models/scope.py` limits a model request to allowed files under the 2 MiB cap. A scan that names a ready model connection now builds model requests through it (ADR-037), and the scope module is called there. The account's code-sharing setting (`accounts.share_code_with_models`, off by default) decides whether source is sent, and `GET` and `PUT /v1/account/code-sharing` change it. File redaction covers known secret shapes only. See `docs/foundation/known-gaps.md`.
Done (D6): persisted activity and partial recovery: committed checkpoints with digest-verified resume, per-attempt persisted activity projected into the status route, static fallback on provider outage, partial reports whose coverage says exactly what ran, and the shared review budget restored across attempts (ADR-032, `docs/foundation/review-activity.md`).
Done: D5, D6 and D7, and wiring a model connection into scan creation (#125, ADR-037, opt-in per scan). Not done: any scan that sends source code to a model, specialist quality measured against the R1.4 corpus, and the hybrid run.

### R1.6 GitHub read-only intake (G1) - closed with R1

Scope: GitHub App intake using the snapshot interface, pinned commit, revoked-access handling, equivalent ZIP deterministic parity.
Done: the installations contract (CTR-006), the read-only client seam with an offline stub, and revoked-access handling at registration and when listing repositories. Done: reading a granted repository at a pinned commit into a project artifact (#119), normalised so the same files give the same bytes and snapshot digest as a ZIP upload, with a scan-level parity test; and the fetch now runs with no database transaction open (#126), so a slow GitHub no longer holds one. The same change added `GET` and `PUT /v1/account/code-sharing`. Tested offline only, against a stub and a fake HTTP transport. The web side landed: a GitHub intake screen (#133), the scan's model connection choice (#129) and the code-sharing switch in Settings (#131), covered by unit tests and browser journeys (axe checks were removed on 4 Dec 2026 by Ibrahim Hamdy's decision). Not done: the App JWT and installation-token exchange, a private repository fetch and the intake route against GitHub (the opt-in live check has not been run; an unauthenticated fetch and the normaliser have, `github-live-check.md`). The App was registered by Ibrahim Hamdy (App ID 6054458, Contents read-only, Metadata read-only); that is recorded in `docs/foundation/github-intake.md`.

### R1.7 Hardening and pilot, release gate (Q1, B3) - closed with R1

Status: **Closed with R1 on 5 Dec 2026 without passing its gate.** The seven-arm pilot, the security regression pass, the release gate and every hosting-dependent item did not run; `docs/releases/r1-release-manifest.md` section 0 records what did run and what did not. Merged: the bounded parallel static analysis with the failure-versus-cancel handling it needed (`docs/foundation/parallel-analysis.md`, the parallel-run entries in `CHANGELOG.md`), and B7, the frontend regression pass, complete for the Chromium scope only (recorded under R1.1). Not started: the seven-arm pilot with ablations at matched budgets, repeated runs and failure-inclusive scoring; the security regression pass; the R1 release gate; and everything that needs a real host. No R1 benchmark result exists and no gate has passed, so R1 is not released.

Scope: observability, cache, bounded parallel execution (serial uncached baseline first), security and frontend regression, then the seven-arm pilot with ablations at matched budgets, repeated runs and failure-inclusive scoring. Then the R1 release manifest and sign-off. The last step, after all of the above, is hosting and cost (ADR-018) and everything that needs a real host: the staging deploy and smoke run, the backup restore drill on a host, isolation verification on the dedicated analyzer host (rootless OCI, gVisor or Firecracker), and the pilot against a hosted analyser. Sign-off items that need host evidence stay open until that step. Depends on R1.5, R1.6 and R1.4.
Release manifest skeleton (A8, draft, every R1.7 value is a marked placeholder; last measured at `637b6d7`, CI run `47493670583`): `docs/releases/r1-release-manifest.md`.

---

## R2 / v0.2: API Security (2 stages)

Scope (Blueprint): URL assets, OpenAPI, supplied observations. Gate: declaration and observation separation and provenance. URL-only assets are registered and never probed. No live target requests until R5.
R1 closed without passing its gate, so R2 starts from R1's remainder and carries it in this order. Each item names what blocks it:

1. **The static tool-`errors` policy.** Any entry in a tool's errors list currently fails the whole scan with no report and no partial result, even when the tool exited normally and returned valid findings. It blocks three of the 64 development repositories (one Semgrep warn-level PartialParsing note, two warn-level Timeout notes on a minified vendored bundle, and a dependency lookup with no offline OSV database for the GIT ecosystem). **Done in R2 (PR pending merge):** Semgrep `PartialParsing` and `Timeout` at level `warn` are now coverage limitations and every other entry stays fatal; the log defect is fixed; the OSV GIT-ecosystem entry is still fatal until its type and level are captured. Original description: which tool errors are fatal was deliberately not changed at R1 closure. The same item carries a log defect: the `ToolFailure` raised for this case has no tool id, so the log says `tool=` blank. Record and evidence: `docs/releases/r1-release-manifest.md` section 0.
2. **The per-user process cap.** The cap counts every task the user owns, so a box already carrying unreaped zombie processes cannot start a sandbox; that is why 14 of the 64 development cases could not be measured.
3. **The all-or-nothing scan outcome.** One failed tool discards the whole scan; the report could carry a partial result with its limitations instead.
4. **The pilot numbers.** The R1 pilot is now HM on 10 declared holdout cases vs R on all 24, 1 repeat, point estimate only (`evaluation/reports/hm-subset-v1.json`: 5 positive, 5 negative; the seven-arm pilot with ablations is a later stage). It was deferred by Ibrahim Hamdy on 5 Dec 2026 and may be tried later, not now. What ran: R on the 24 holdout cases (no score), HM attempted on 3 of 10 and none measured (`docs/releases/r1-release-manifest.md` section 0). No benchmark result exists. It is not fully available either: `docs/foundation/pilot-design.md` section 14 records that the split v1 holdout is already spent for WK-015 and WK-016, so those two weaknesses cannot be scored on it and a cohort or a split has to be decided first.
5. **The four R1 sign-offs.** None was given.
6. **Zero-data-retention.** A paid model is not a prerequisite for anything in this roadmap: building and the pilot run on free models. The only model runs so far went to a free endpoint that does not guarantee ZDR, on public development cases. A production ZDR claim depends on the provider chosen at deployment; that is a deployment decision, not a prerequisite for building or for a pilot.


### R2.1 OpenAPI and supplied evidence intake (E1, part 1) - Not started

Scope: OpenAPI file intake with local references only, sanitized observation intake, URL asset registration without probing, size limits (OpenAPI 5 MiB, observations 10 MiB and 10,000 records as provisional limits), stale and malformed evidence handling.
Done: nothing. Not done: everything.

### R2.2 Contract checks, provenance and gate (E1, part 2) - Not started

Scope: report separates declared facts from observed facts by source and scope, contract specialist evaluated against deterministic checks before it is enabled, gate evidence for separation and provenance.
Done: nothing. Not done: everything.

---

## R3 / v0.3: Contextual Intelligence (3 stages)

Scope (Blueprint): internal policies, linked evidence, Ask TraceX. Gate: link, citation and abstention, and a cross-artifact cohort.

### R3.1 Policy input and verified links (P6, part 1) - Not started

Scope: role and policy input, verified links to source or API evidence, conflicting or unrelated records keep separate scopes.
Done: nothing. Not done: everything.

### R3.2 Ask TraceX (T1) - Not started

Scope: read-only assistant scoped to a selected review or finding, citations that resolve, abstention when evidence is missing, separate request budget, scope enforcement.
Done: nothing. Not done: everything.

### R3.3 Cross-artifact evaluation and gate (P6, part 2) - Not started

Scope: cross-artifact cohort, optional access-policy specialist only if the evaluation shows a gap, link, citation and abstention gate evidence.
Done: nothing. Not done: everything.

---

## R4 / v0.4: Vulnerability Lifecycle (4 stages)

Scope (Blueprint): history, dispositions, PDF, notifications, patch preview, approved GitHub PR, recheck. Gate: exact-base and diff, retry, export and comparison regression. Still no live target requests.

### R4.1 Review history and dispositions (C1, part 1) - Not started

Scope: comparison of two compatible reviews (new, existing, no longer observed), visible incompatible coverage, finding status and notes.
Done: nothing. Not done: everything.

### R4.2 Notifications and exports (C1, part 2) - Not started

Scope: PDF from saved report data, opt-in completion notification, optional SARIF for supported source findings, saved-projection parity.
Done: nothing. Not done: everything.

### R4.3 Patch preview and recheck (F1) - Not started

Scope: exact diff against a pinned base, approval, ZIP or OpenAPI export from a separate copy, stale approval denied, original unchanged, comparable recheck with verified and pending conditions.
Done: nothing. Not done: everything.

### R4.4 Approved GitHub fix PR and gate (F2) - Not started

Scope: separate write approval bound to repository, target branch, base commit and diff, idempotent single PR on retry, mismatch or revoked access stops execution, merge verified separately from the recheck, then the R4 gate.
Done: nothing. Not done: everything.

---

## R5 / v0.5: Authorized Dynamic Security (3 stages)

Scope (Blueprint): separate lab-first live runtime and scoped DAST. Gate: authorization, stop, isolation and a labeled lab cohort. First release in which live target requests are allowed.

### R5.1 Target grant and isolated lab runner (D1, part 1) - Not started

Scope: explicit scoped target grant with expiry and revocation, separate runner with no default route to the static sandbox network or private services, emergency stop.
Done: nothing. Not done: everything.

### R5.2 Scope, expiry and stop verification (D1, part 2) - Not started

Scope: scope, expiry, revocation and stop tests that must pass before anything is enabled.
Done: nothing. Not done: everything.

### R5.3 Bounded live review and lab cohort (D2) - Not started

Scope: bounded authorized live integration feeding the common evidence and coverage pipeline, labeled lab cohort, gate evidence.
Done: nothing. Not done: everything.

---

## R6 / v1.0: Integrated Security Platform (4 stages)

Scope (Blueprint): schedules, advisory refresh, collaboration and RBAC, operational maturity, gated expansion. Gate: cumulative regression, reauthorization and a recovery drill.

### R6.1 Schedules and advisory refresh (M1) - Not started

Scope: opt-in schedules with bounded execution, idempotent triggers, trigger-time permission check, versioned advisory refresh for a pinned dependency inventory.
Done: nothing. Not done: everything.

### R6.2 Team collaboration and roles (TM1) - Not started

Scope: invitations, roles, report access, finding assignment, revoked sessions and jobs, role matrix and isolation verification. Personal projects stay available.
Done: nothing. Not done: everything.

### R6.3 Language and provider expansion (X1) - Not started

Scope: measured candidates only, each passing licence, compatibility, family coverage and cost gates. Failed candidates are deferred with a recorded reason.
Done: nothing. Not done: everything.

### R6.4 Operational maturity and final gate (O1) - Not started

Scope: backup and restore with versioned artifacts and ownership checks, rollback, queue limits, security checks, cumulative regression, reauthorization, recovery drill, release sign-off.
Done: nothing. Not done: everything.

---

## Updating this file

- Change a stage's status only with evidence: a named passing test run, an accepted gap, or a gate record.
- Move an item between "Done", "Written but not verified" and "Not started" in the same change that proves it.
- Everything built stays attributed to stage zero until stage zero closes. Nothing is moved into a release stage's Done list; release stages start clean.
- When the Blueprint changes, update this file in the same reviewed change.
- Record gate results and release manifests where the Blueprint says, not here. This file points to them.

---

## Last step: work that depends on the hosting decision (ADR-018)

Decided by Ibrahim Hamdy, relayed 4 Dec 2026: everything that needs a real host is the last step of the roadmap, after every stage above. Hosting and cost (ADR-018) is still open, and nothing built or planned before this step waits on it. Until the decision is made, each item below stays unverified and no document may say otherwise:

- Staging and production deployment steps, a registry, image tags and image digests for a released build (release manifest sections 3 and 8 keep them as placeholders).
- Verification of rootless Podman, and of any other isolation backend, on a host other than the GitHub-hosted CI runner (ADR-040).
- The dedicated analyzer host and the verification of isolation on it. gVisor and Firecracker are not built and stay unbuilt until this step.
- The pilot against a hosted analyser and Docker-host verification.
- A backup and restore drill on a hosted database with measured RPO and RTO (the smoke script `scripts/backup_restore_smoke.sh` is not that drill).
- Region and the open privacy items that depend on where data lives (ADR-019).

This section records the order. It does not decide hosting, and no hosting cost or provider is chosen here.

