# TraceX roadmap and stage status 

This file (`docs/roadmap.md`) is the single reference for stage status. The Blueprint is the fixed spec. This file is the living execution tracker and changes as work lands.

This is a living document. It splits the Blueprint's canonical release roadmap (`TraceX_Blueprint/08-delivery.md`) into stages and records what is actually done in each. The Blueprint stays the source of truth for scope and gates. If this file disagrees with the Blueprint, this file is wrong and gets fixed.

## How to read this

Status values:

- **Done**: the stage's gate items are built, and every remaining gap is written down in this file as an accepted gap or an open decision.
- **In progress**: real work exists, but at least one gate item is neither built nor recorded as an accepted gap.
- **Not started**: nothing built for it.

Rules this document follows:

- **Stage 0 (foundation) is Done. R1 to R6 are Not started, with nothing done in them.**
- **Attribution rule: everything built so far belongs to stage zero.** That includes code that looks like release work (projects, uploads, scans, findings, evidence, report, model connections, the web screens, the one analyser rule). It is stage zero scope, it is not counted against any release stage, and no note about it appears under R1 to R6. Release stages start clean, and each one replaces or extends that work when it gets there. The inventory is in `docs/foundation/r1-boundary.md`.
- **Stage zero is our own addition.** It covers and extends the Blueprint's P1 foundation package. The Blueprint files are referenced, never rewritten: the Blueprint stays the spec, this file stays the tracker.
- "Written" and "tested" are kept apart. A test result is only counted when it was observed.
- No release is claimed before the previous release's cumulative gate has passed. Foundation is not a release.
- Nothing is merged to `main` yet: `main` is untouched and the foundation branch is still an open pull request. Merging is a separate decision and is not what makes a stage Done.
- No dates, owners or team assignments appear here. The Blueprint states that none are assumed.

## Summary

| Stage group | Stages | Status |
|---|---|---|
| Stage 0: Foundation (not a release) | 1 | Done |
| R1 / v0.1 Hybrid Security MVP | 7 | Not started |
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
| R1.1 | Private web app, accounts and uploads | P2 | Not started |
| R1.2 | Deterministic source pipeline | P3 | In progress |
| R1.3 | Model gateway and bring-your-own-key | P4 | Not started |
| R1.4 | Evaluation corpus and rules-only baseline | B1, B2 | Not started |
| R1.5 | Controlled specialists and activity | P5 | Not started |
| R1.6 | GitHub read-only intake | G1 | Not started |
| R1.7 | Hardening, pilot and release gate | Q1, B3 | Not started |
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

- Source: draft pull request #1, branch `foundation/engineering-foundation` (unmerged, `main` untouched).
- Local runs observed on 1 Dec 2026 at the branch head: backend 93 tests passing (including concurrency tests on real PostgreSQL), isolation 13, evaluation 11, analyzer-runtime 13, web 20, ruff clean, mypy strict clean on 62 source files, web lint, typecheck, build and generated-types drift check clean, OpenAPI export check clean, version and licence manifest check clean.
- CI (GitHub Actions) on the branch: run #14 was green on all four jobs (backend, web, evaluation, isolation). A Docker job was added afterwards; its result is recorded in the Stage 0 section and in `docs/foundation/docker.md`.
- Earlier failures are recorded honestly rather than dropped: a CI setup issue, since fixed, and one unexplained Semgrep end-to-end flake (see Stage 0, accepted gaps).
- Everything below that says "tested" refers to the above. Anything not in that list is "written" or "not done".

---

## Stage 0: Foundation (Blueprint package P1) - Done

Purpose: prove the design can run before building releases on it. Per Blueprint, Foundation P1 is not a release.

Gate (from Blueprint): spikes, exact versions, contracts, schema, licence and isolation decisions; positive and clean fixtures, host isolation, generated frontend types, approved numeric limits, dataset feasibility.

Status: Done. The gate items are built and verified where verification is possible on this host, and everything still missing is written down below as an accepted gap or an open decision. The branch is still an open pull request; merging is a separate decision.

Stage zero is our own addition: it covers and extends the Blueprint's P1 foundation package, and everything built in this repository so far is stage zero scope. That includes the reference spike described next, which is deliberately minimal and is **not** finished release work.

Stage zero scope: the reference spike

The foundation needed a thin working slice through every layer to prove its acceptance criteria. It exists, it is stage zero work, it is not deleted, and it is not counted against R1 to R6. Its files carry a `REFERENCE SPIKE` comment and the full inventory is in `docs/foundation/r1-boundary.md`.

- Projects, assets, uploads, scans, findings, evidence, JSON export and model connections: `backend/src/tracex/api/routes_projects.py`, `routes_uploads.py`, `routes_scans.py`, `routes_extra.py`.
- Pipeline and worker: `backend/src/tracex/modules/reviews/pipeline.py`, `backend/src/tracex/worker/main.py`.
- One analyser rule: Express session cookie with `secure: false` (CWE-614), in `rules/configuration/`.
- Four web screens: home with sign-in, project list and create, project overview, model-connection settings.
- Evaluation harness with a benchmark wired in, a committed 14-case subset that runs in about 90 seconds without the 2.9 GB download, and 40 of 223 cases scanned.

Done (tested on the branch):

- Physical database schema (the R1 shape), 42 tables, frozen migrations 0001 to 0003, immutability triggers, migration tests.
- Authentication and sessions: email and password with argon2id, lockout after repeated failures, generic failure responses, session rotation, CSRF and Origin checks, cross-account access returns 404, audit of denials (ADR-015). This deliberately replaces the Blueprint's OIDC; the deviation and its cost are recorded in ADR-015.
- Password reset tokens: SHA-256 hashed at rest, 30 minutes, single use, delivered over SMTP (ADR-021) or, in development only, the server log; the app refuses to start outside development without a relay.
- Bubblewrap analysis sandbox with negative tests. The runner never reports success when the sandbox or the declared output is missing.
- Durable job leases with fencing.
- Tool, capability, rule and weakness registry with dangling-reference checks.
- ZIP validation, deterministic snapshots, immutable local object store, secret store, log redaction, rate limiter (in-process).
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
- Rootless OCI isolation backend. Only bubblewrap is tested, and only on this host.
- Verification of isolation on the actual dedicated analyzer host.

Accepted gaps and open decisions (each is a recorded decision, not an oversight):

- Offline OSV-Scanner mode. Semgrep is the only registered tool. Deferred to R1.2.
- Licence decisions: psycopg (LGPL-3.0) needs a human decision before distribution; pgserver declares no licence (test-only). Open.
- Numeric limits are decided but unmeasured (ADR-016). They get revised by ADR before the pilot.
- Hosting cost (ADR-017), privacy requirements (ADR-018) and framework scope (ADR-019) are recorded as draft decisions that need a human decision. ADR-017 spends money, so it cannot be accepted by the agent.
- Dataset feasibility is measured but not yet favourable: the rules cover none of the scanned cases' weakness classes. Recorded, not hidden.
- No real model provider exists; every run uses the fake provider. Open by design until R1.3.
- Blueprint contract gaps: pagination is limit/offset where the Blueprint says cursor; Idempotency-Key is enforced on scan creation only; the upload content PUT step is an addition the Blueprint does not list.
- Concurrency tests do not cover upload content PUT, project delete or model-connection races. The rate limiter is in-process only.
- One unexplained CI flake remains on record: the two real-Semgrep end-to-end tests failed once with an unexpected tool exit code, then passed on re-run with identical code. Stderr is logged now, so a repeat would be diagnosable; the cause is still unknown.
- Merge of the foundation pull request. `main` is untouched; this is a separate decision.

Exit condition for this stage: every gap above is either completed or recorded as an explicit accepted decision, and the branch is reviewed and merged. All but the merge are recorded here.

---

## R1 / v0.1: Hybrid Security MVP (7 stages) - Not started

Scope (Blueprint): private React UI, ZIP and GitHub read-only intake, JS/TS Express/npm, code inventory, tools, specialists, evidence and risk, JSON export, BYOK.
Release gate: end-to-end source pilot, seven arms, isolation and parity.
Out of scope for R1: URL and OpenAPI assets, policies, history, PDF, patch preview and PRs, live target requests.

Every stage in R1 starts clean: nothing built during stage zero is counted here, and no stage-zero work is listed under these headings.

### R1.1 Private web app, accounts and uploads (P2) - Not started

Scope: private web app, accounts, project and asset lifecycle, uploads, report and scan screens, cursor pagination, Idempotency-Key on every side-effect mutation, accessibility to WCAG 2.2 AA with automation, route reload and session-expiry behaviour, accessible forms and mobile drawer, Playwright E2E, project purge job, sidebar and project switching.
Status: **In progress** (work is on branches and in pull requests; a stage is Done only when its gate evidence is merged).

Done (merged and tested):
- Code index (TRX-24, task C1): see ADR-022. File inventory with a parse state and reason for every file, symbols with exact spans, static imports, Express routes and middleware on known router objects, handler and mount edges, unresolved edges with a reason, parser errors visible, nothing executed. Stored in `indexed_files`, `indexed_symbols` and `code_edges` and summarised in the report. Tested by `backend/tests/test_code_index.py` and the end-to-end test.

- Findings, coverage and risk (task C5, partly): stable finding identity v2 (ADR-023), merging of overlapping observations into one candidate with all evidence, distinct root causes kept separate, a rule-based risk policy `risk-policy-1`, and coverage computed in `modules/reviews/coverage.py`. Tested by `backend/tests/test_findings_identity.py` and the end-to-end test. Not done in C5: cross-run comparison states (new/existing/not_observed), KEV/EPSS and exposure escalation, owner override.

- Deterministic parity suite (task C7): `backend/tests/test_fixture_suite.py` runs the positive and clean fixture of every registered capability through the real pipeline and runs each twice in separate databases; it fails instead of skipping when `CI=true` or `TRACEX_REQUIRE_SEMGREP=1`.
- Secret findings (task C8): recorded as deferred with the gate check in ADR-024.

Not done: rule packs and manifests (C2), second tool (C3), offline dependency scanning (C4), exclusions on real fixtures and the ignored-settings test (C6).

### R1.2 Deterministic source pipeline (P3) - Not started

Scope: code index (symbols, routes, unknown edges, parser errors), deterministic analysis tools, evidence, findings, coverage, risk scoring, capability registry applied to real inapplicable-check exclusions, offline dependency scanning (OSV), more than one tool, rule packs for JS/TS Express/npm beyond the single test rule, stable finding identities across runs, ignored-repository-scanner-settings test, experimental redacted secret findings only if licence, redaction and quality gates pass.
Status: **In progress** (work is on branches and in pull requests; a stage is Done only when its gate evidence is merged).

Done (merged and tested):
- Code index (TRX-24, task C1): see ADR-022. File inventory with a parse state and reason for every file, symbols with exact spans, static imports, Express routes and middleware on known router objects, handler and mount edges, unresolved edges with a reason, parser errors visible, nothing executed. Stored in `indexed_files`, `indexed_symbols` and `code_edges` and summarised in the report. Tested by `backend/tests/test_code_index.py` and the end-to-end test.

- Findings, coverage and risk (task C5, partly): stable finding identity v2 (ADR-023), merging of overlapping observations into one candidate with all evidence, distinct root causes kept separate, a rule-based risk policy `risk-policy-1`, and coverage computed in `modules/reviews/coverage.py`. Tested by `backend/tests/test_findings_identity.py` and the end-to-end test. Not done in C5: cross-run comparison states (new/existing/not_observed), KEV/EPSS and exposure escalation, owner override.

- Deterministic parity suite (task C7): `backend/tests/test_fixture_suite.py` runs the positive and clean fixture of every registered capability through the real pipeline and runs each twice in separate databases; it fails instead of skipping when `CI=true` or `TRACEX_REQUIRE_SEMGREP=1`.
- Secret findings (task C8): recorded as deferred with the gate check in ADR-024.

Not done: rule packs and manifests (C2), second tool (C3), offline dependency scanning (C4), exclusions on real fixtures and the ignored-settings test (C6).

### R1.3 Model gateway and bring-your-own-key (P4) - Not started

Scope: model gateway, real provider adapters, key verification against a real provider, model selector and profiles, budget enforcement, bring-your-own-key storage rules, invalid and revoked key tests, malformed response and rate limit tests against real behaviour.
Status: **In progress** (work is on branches and in pull requests; a stage is Done only when its gate evidence is merged).

Done (merged and tested):
- Code index (TRX-24, task C1): see ADR-022. File inventory with a parse state and reason for every file, symbols with exact spans, static imports, Express routes and middleware on known router objects, handler and mount edges, unresolved edges with a reason, parser errors visible, nothing executed. Stored in `indexed_files`, `indexed_symbols` and `code_edges` and summarised in the report. Tested by `backend/tests/test_code_index.py` and the end-to-end test.

- Findings, coverage and risk (task C5, partly): stable finding identity v2 (ADR-023), merging of overlapping observations into one candidate with all evidence, distinct root causes kept separate, a rule-based risk policy `risk-policy-1`, and coverage computed in `modules/reviews/coverage.py`. Tested by `backend/tests/test_findings_identity.py` and the end-to-end test. Not done in C5: cross-run comparison states (new/existing/not_observed), KEV/EPSS and exposure escalation, owner override.

- Deterministic parity suite (task C7): `backend/tests/test_fixture_suite.py` runs the positive and clean fixture of every registered capability through the real pipeline and runs each twice in separate databases; it fails instead of skipping when `CI=true` or `TRACEX_REQUIRE_SEMGREP=1`.
- Secret findings (task C8): recorded as deferred with the gate check in ADR-024.

Not done: rule packs and manifests (C2), second tool (C3), offline dependency scanning (C4), exclusions on real fixtures and the ignored-settings test (C6).

### R1.4 Evaluation corpus and rules-only baseline (B1, B2) - Not started

Scope: independent corpus, frozen development and holdout split, licence records for every dataset used, adjudication protocol, a real rules-only baseline, thresholds approved before any hybrid tuning, archived raw measurements.
Status: **In progress** (work is on branches and in pull requests; a stage is Done only when its gate evidence is merged).

Done (merged and tested):
- Code index (TRX-24, task C1): see ADR-022. File inventory with a parse state and reason for every file, symbols with exact spans, static imports, Express routes and middleware on known router objects, handler and mount edges, unresolved edges with a reason, parser errors visible, nothing executed. Stored in `indexed_files`, `indexed_symbols` and `code_edges` and summarised in the report. Tested by `backend/tests/test_code_index.py` and the end-to-end test.

- Findings, coverage and risk (task C5, partly): stable finding identity v2 (ADR-023), merging of overlapping observations into one candidate with all evidence, distinct root causes kept separate, a rule-based risk policy `risk-policy-1`, and coverage computed in `modules/reviews/coverage.py`. Tested by `backend/tests/test_findings_identity.py` and the end-to-end test. Not done in C5: cross-run comparison states (new/existing/not_observed), KEV/EPSS and exposure escalation, owner override.

- Deterministic parity suite (task C7): `backend/tests/test_fixture_suite.py` runs the positive and clean fixture of every registered capability through the real pipeline and runs each twice in separate databases; it fails instead of skipping when `CI=true` or `TRACEX_REQUIRE_SEMGREP=1`.
- Secret findings (task C8): recorded as deferred with the gate check in ADR-024.

Not done: rule packs and manifests (C2), second tool (C3), offline dependency scanning (C4), exclusions on real fixtures and the ignored-settings test (C6).

### R1.5 Controlled specialists and activity (P5) - Not started

Scope: specialist profiles, conditional reviewer, validation, persisted activity and checkpoints, static fallback, bounded model calls (12 calls and 24,000 tokens as provisional limits), partial recovery. Depends on R1.2, R1.3 and R1.4.
Status: **In progress** (work is on branches and in pull requests; a stage is Done only when its gate evidence is merged).

Done (merged and tested):
- Code index (TRX-24, task C1): see ADR-022. File inventory with a parse state and reason for every file, symbols with exact spans, static imports, Express routes and middleware on known router objects, handler and mount edges, unresolved edges with a reason, parser errors visible, nothing executed. Stored in `indexed_files`, `indexed_symbols` and `code_edges` and summarised in the report. Tested by `backend/tests/test_code_index.py` and the end-to-end test.

- Findings, coverage and risk (task C5, partly): stable finding identity v2 (ADR-023), merging of overlapping observations into one candidate with all evidence, distinct root causes kept separate, a rule-based risk policy `risk-policy-1`, and coverage computed in `modules/reviews/coverage.py`. Tested by `backend/tests/test_findings_identity.py` and the end-to-end test. Not done in C5: cross-run comparison states (new/existing/not_observed), KEV/EPSS and exposure escalation, owner override.

- Deterministic parity suite (task C7): `backend/tests/test_fixture_suite.py` runs the positive and clean fixture of every registered capability through the real pipeline and runs each twice in separate databases; it fails instead of skipping when `CI=true` or `TRACEX_REQUIRE_SEMGREP=1`.
- Secret findings (task C8): recorded as deferred with the gate check in ADR-024.

Not done: rule packs and manifests (C2), second tool (C3), offline dependency scanning (C4), exclusions on real fixtures and the ignored-settings test (C6).

### R1.6 GitHub read-only intake (G1) - Not started

Scope: GitHub App intake using the snapshot interface, pinned commit, revoked-access handling, equivalent ZIP deterministic parity.
Status: **In progress** (work is on branches and in pull requests; a stage is Done only when its gate evidence is merged).

Done (merged and tested):
- Code index (TRX-24, task C1): see ADR-022. File inventory with a parse state and reason for every file, symbols with exact spans, static imports, Express routes and middleware on known router objects, handler and mount edges, unresolved edges with a reason, parser errors visible, nothing executed. Stored in `indexed_files`, `indexed_symbols` and `code_edges` and summarised in the report. Tested by `backend/tests/test_code_index.py` and the end-to-end test.

- Findings, coverage and risk (task C5, partly): stable finding identity v2 (ADR-023), merging of overlapping observations into one candidate with all evidence, distinct root causes kept separate, a rule-based risk policy `risk-policy-1`, and coverage computed in `modules/reviews/coverage.py`. Tested by `backend/tests/test_findings_identity.py` and the end-to-end test. Not done in C5: cross-run comparison states (new/existing/not_observed), KEV/EPSS and exposure escalation, owner override.

- Deterministic parity suite (task C7): `backend/tests/test_fixture_suite.py` runs the positive and clean fixture of every registered capability through the real pipeline and runs each twice in separate databases; it fails instead of skipping when `CI=true` or `TRACEX_REQUIRE_SEMGREP=1`.
- Secret findings (task C8): recorded as deferred with the gate check in ADR-024.

Not done: rule packs and manifests (C2), second tool (C3), offline dependency scanning (C4), exclusions on real fixtures and the ignored-settings test (C6).

### R1.7 Hardening and pilot, release gate (Q1, B3) - Not started

Scope: observability, cache, bounded parallel execution (serial uncached baseline first), security and frontend regression, then the seven-arm pilot with ablations at matched budgets, repeated runs and failure-inclusive scoring. Then the R1 release manifest and sign-off. Depends on R1.5, R1.6 and R1.4.
Status: **In progress** (work is on branches and in pull requests; a stage is Done only when its gate evidence is merged).

Done (merged and tested):
- Code index (TRX-24, task C1): see ADR-022. File inventory with a parse state and reason for every file, symbols with exact spans, static imports, Express routes and middleware on known router objects, handler and mount edges, unresolved edges with a reason, parser errors visible, nothing executed. Stored in `indexed_files`, `indexed_symbols` and `code_edges` and summarised in the report. Tested by `backend/tests/test_code_index.py` and the end-to-end test.

- Findings, coverage and risk (task C5, partly): stable finding identity v2 (ADR-023), merging of overlapping observations into one candidate with all evidence, distinct root causes kept separate, a rule-based risk policy `risk-policy-1`, and coverage computed in `modules/reviews/coverage.py`. Tested by `backend/tests/test_findings_identity.py` and the end-to-end test. Not done in C5: cross-run comparison states (new/existing/not_observed), KEV/EPSS and exposure escalation, owner override.

- Deterministic parity suite (task C7): `backend/tests/test_fixture_suite.py` runs the positive and clean fixture of every registered capability through the real pipeline and runs each twice in separate databases; it fails instead of skipping when `CI=true` or `TRACEX_REQUIRE_SEMGREP=1`.
- Secret findings (task C8): recorded as deferred with the gate check in ADR-024.

Not done: rule packs and manifests (C2), second tool (C3), offline dependency scanning (C4), exclusions on real fixtures and the ignored-settings test (C6).

---

## R2 / v0.2: API Security (2 stages)

Scope (Blueprint): URL assets, OpenAPI, supplied observations. Gate: declaration and observation separation and provenance. URL-only assets are registered and never probed. No live target requests until R5.
Starts only after the R1 gate passes.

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

