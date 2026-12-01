# TraceX roadmap and stage status

This file (`docs/roadmap.md`) is the single reference for stage status. The Blueprint is the fixed spec. This file is the living execution tracker and changes as work lands.

This is a living document. It splits the Blueprint's canonical release roadmap (`TraceX_Blueprint/08-delivery.md`) into stages and records what is actually done in each. The Blueprint stays the source of truth for scope and gates. If this file disagrees with the Blueprint, this file is wrong and gets fixed.

## How to read this

Status values:

- **Done**: meets the Blueprint's own definition (reviewed change, passing tests, updated documentation, gate evidence).
- **In progress**: real work exists, but at least one of those four is still missing.
- **Not started**: nothing built for it.

Rules this document follows:

- Nothing is marked Done until it is reviewed and merged. Today nothing is merged, so no stage is Done.
- "Written" and "tested" are kept apart. A test result is only counted when it was observed.
- No release is claimed before the previous release's cumulative gate has passed. Foundation is not a release.
- No dates, owners or team assignments appear here. The Blueprint states that none are assumed.
- Early slices of R1 work already exist on the foundation branch. They are credited under the R1 stages they belong to, and the R1 stages stay In progress, not Done.

## Summary

| Stage group | Stages | Status |
|---|---|---|
| Stage 0: Foundation (not a release) | 1 | In progress |
| R1 / v0.1 Hybrid Security MVP | 7 | 4 In progress, 3 Not started |
| R2 / v0.2 API Security | 2 | Not started |
| R3 / v0.3 Contextual Intelligence | 3 | Not started |
| R4 / v0.4 Vulnerability Lifecycle | 4 | Not started |
| R5 / v0.5 Authorized Dynamic Security | 3 | Not started |
| R6 / v1.0 Integrated Security Platform | 4 | Not started |

Stage counts are chosen per release from its size and content. They are not fixed quotas.

## All stages at a glance

| Stage | Name | Blueprint package | Status |
|---|---|---|---|
| 0 | Foundation (not a release) | P1 | In progress |
| R1.1 | Private web app, accounts and uploads | P2 | In progress |
| R1.2 | Deterministic source pipeline | P3 | In progress |
| R1.3 | Model gateway and bring-your-own-key | P4 | In progress |
| R1.4 | Evaluation corpus and rules-only baseline | B1, B2 | In progress |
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
- Last observed local run: 74 backend tests passing (including concurrency tests on real PostgreSQL), 13 isolation tests, 6 evaluation tests, 15 web unit tests, ruff check clean, mypy strict clean on 61 source files, web lint, typecheck, build and generated-types drift check clean.
- CI (GitHub Actions) on the branch: runs were green on overall status (individual job logs were not all read). Two failures happened and are recorded honestly: one CI setup issue, since fixed, and one unexplained flake (see Stage 0, Not done). A final diagnostics commit was still landing when this was written, so the newest commit has not been observed in CI by this document.
- The end-to-end path API, upload, scan, worker, Semgrep in sandbox, report ran in CI and returned the expected finding, except for the flake noted above.
- Everything below that says "tested" refers to the above. Anything not in that list is "written" or "not done".

---

## Stage 0: Foundation (Blueprint package P1) - In progress

Purpose: prove the design can run before building releases on it. Per Blueprint, Foundation P1 is not a release.

Gate (from Blueprint): spikes, exact versions, contracts, schema, licence and isolation decisions; positive and clean fixtures, host isolation, generated frontend types, approved numeric limits, dataset feasibility.

Done (tested on the branch):

- R1 physical database schema, 42 tables, frozen migration, immutability triggers, tests.
- Bubblewrap analysis sandbox with negative tests. The runner never reports success when the sandbox or the declared output is missing.
- Durable job leases with fencing.
- Tool, capability, rule and weakness registry with dangling-reference checks.
- ZIP validation, deterministic snapshots, immutable local object store, log redaction, rate limiter, sessions.
- End-to-end worker spike: ZIP, sandboxed Semgrep, evidence, finding, coverage, report.
- Pinned Python and npm lockfiles, version and licence manifest with drift check.
- OpenAPI contract export with a drift test, generated TypeScript types.
- CI enforcing ruff, mypy strict, backend tests, isolation and evaluation jobs, Semgrep installed so the e2e test runs.
- Architecture decision records ADR-001 to ADR-014 and a known-gaps file.
- HTTP API moved to the Blueprint paths (`/v1`, `/auth`) with the contract shapes CTR-001 to CTR-010 (ADR-014), OpenAPI, generated types, manifest, tests and docs regenerated together.
- API split into route modules with a shared dependencies object, OpenAPI output verified identical.
- Concurrency tests on real PostgreSQL for scan creation, finalize and cancel. They found a real race (the active-scan limit could be exceeded by parallel requests), fixed by locking the account row during scan creation.

Written but not tested or not run:

- `compose.yaml` and the backend Dockerfile. No Docker daemon on the build host. CI only validates the compose file syntax.

Not done:

- Rootless OCI isolation backend. Only bubblewrap is tested.
- Verification of isolation on the actual dedicated analyzer host.
- Offline OSV-Scanner mode. Semgrep is the only registered tool.
- Licence decisions: psycopg (LGPL-3.0) needs a human decision before distribution, pgserver declares no licence (test-only).
- Numeric limits are provisional and unmeasured. They need to be verified and revised by ADR before the pilot.
- Dataset feasibility, hosting cost and privacy requirement checks.
- A real OIDC provider check. The flow is tested only against an in-process fake provider.
- The lockfile was generated in one environment. CI is its first install elsewhere.
- Unexplained CI flake: the two real-Semgrep end-to-end tests failed once in CI with an unexpected tool exit code, then passed on re-run with identical code. The cause is not found because tool stderr was not logged. A diagnostics change that logs it is committed but its CI behaviour is not yet observed.
- Blueprint contract gaps: pagination is limit/offset where the Blueprint says cursor. Idempotency-Key is enforced on scan creation only, the Blueprint asks for it on all side-effect mutations. The upload content PUT step is an addition the Blueprint does not list.
- Concurrency tests do not cover upload content PUT, project delete or model-connection races. The rate limiter is in-process only.
- Review and merge of the foundation branch.

Exit condition for this stage: every item under "Not done" is either completed or recorded as an explicit accepted decision, and the branch is reviewed and merged.

---

## R1 / v0.1: Hybrid Security MVP (7 stages)

Scope (Blueprint): private React UI, ZIP and GitHub read-only intake, JS/TS Express/npm, code inventory, tools, specialists, evidence and risk, JSON export, BYOK.
Release gate: end-to-end source pilot, seven arms, isolation and parity.
Out of scope for R1: URL and OpenAPI assets, policies, history, PDF, patch preview and PRs, live target requests.

### R1.1 Private web app, accounts and uploads (P2) - In progress

Done (tested): session auth, CSRF and Origin checks, cross-account access returns 404, project create, list, get, rename, delete (delete makes it inaccessible), assets, upload intents, content upload, artifact finalize with size and digest check and archive validation, no reuse of a used intent, all under `/v1` and `/auth`. OIDC code flow with PKCE, state and nonce against a fake provider, login and callback routes. Web app on the Blueprint stack (React Router, Tailwind, shadcn-style primitives, TanStack Query, React Hook Form, Zod, generated types), with home, project list and create, project overview and model-connection settings screens, 15 unit tests.
Not done: web screens for upload, scan and report (R1 work, not a foundation gap). Cursor pagination. Idempotency-Key on every side-effect mutation. Accessibility automation (WCAG 2.2 AA is unverified). Real OIDC provider. Route reload and session expiry behaviour in the browser. Accessible forms and mobile drawer. Playwright E2E and accessibility checks (deferred). Project purge job (deferred). The sidebar and project switching experience.

### R1.2 Deterministic source pipeline (P3) - In progress

Done (tested): scan creation with Idempotency-Key (replay, conflict, missing key), scan get and cancel, worker, Semgrep in sandbox, evidence, finding and coverage records, report and JSON export, findings and evidence endpoints, rule registry.
Not done: code index (symbols, routes, unknown edges, parser errors), risk scoring, capability registry applied to real inapplicable-check exclusions, offline dependency scanning (OSV), more than one tool, rule packs for JS/TS Express/npm beyond the single test rule, stable finding identities across runs, ignored-repository-scanner-settings test, experimental redacted secret findings (only if licence, redaction and quality gate pass).

### R1.3 Model gateway and bring-your-own-key (P4) - In progress

Done (tested): model connection endpoints against a fake provider with the Blueprint states `pending_verification`, `ready`, `unavailable`, `revoked`, secrets only through the secret store and never in responses, logs, audit or database rows, and a settings screen for connections.
Not done: any real provider adapter, key verification against a real provider, model selector, profiles, budget enforcement, invalid and revoked key tests, malformed response and rate limit tests against real behaviour. No model-provider calls exist yet.

### R1.4 Evaluation corpus and rules-only baseline (B1, B2) - In progress

Done (tested): evaluation scaffold with scoring and synthetic manifests, 6 tests.
Not done: independent corpus, frozen development and holdout split, licence records, adjudication protocol, rules-only baseline run, thresholds approved before any hybrid tuning, archived raw measurements.

### R1.5 Controlled specialists and activity (P5) - Not started

Scope: specialist profiles, conditional reviewer, validation, persisted activity and checkpoints, static fallback, bounded model calls (12 calls, 24,000 tokens as provisional limits), partial recovery. Depends on R1.2, R1.3 and R1.4.
Done: nothing.
Not done: everything in the scope above.

### R1.6 GitHub read-only intake (G1) - Not started

Scope: GitHub App intake using the snapshot interface, pinned commit, revoked-access handling, equivalent ZIP deterministic parity.
Done: nothing. The GitHub intake routes (installations and repositories listing) are absent, and scan intake from GitHub returns 501.
Not done: everything in the scope above.

### R1.7 Hardening and pilot, release gate (Q1, B3) - Not started

Scope: observability, cache, bounded parallel execution (serial uncached baseline first), security and frontend regression, then the seven-arm pilot with ablations at matched budgets, repeated runs and failure-inclusive scoring. Then the R1 release manifest and sign-off. Depends on R1.5, R1.6 and R1.4.
Done: nothing beyond the CI and request-id groundwork already counted in Stage 0.
Not done: everything in the scope above, and the release gate itself.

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

- Change a stage's status only with evidence: a merged reviewed change, a named passing test run, or a gate record.
- Move an item between "Done", "Written but not tested" and "Not done" in the same change that proves it.
- When the Blueprint changes, update this file in the same reviewed change.
- Record gate results and release manifests where the Blueprint says, not here. This file points to them.
