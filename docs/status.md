# Status

Where the work stands, what each phase carries, and what the roadmap still owes. A dated snapshot stays dated: the page
says what was true when it was written, and the date is part of the claim. What has never run is in [gaps.md](gaps.md),
not here.

## Snapshot, 6 December 2026

This document is a reconstruction from the supplied source archive and its recorded checks, not a new execution result. The revised documentation does not modify runtime code.

### Phase 1
Delivered. Phase 1 was built on the groundwork recorded here: the architecture, the contracts, the schema, the local runtime, identity, durable jobs, storage interfaces and initial analysis, all covered by the test suite. That work is Phase 1's groundwork, not a phase of its own.

Both Phase 1 proofs are closed: a live run in which the source specialist completed and its claim was validated at E3 (`docs/records/live-runs/2026-12-06-live-run-specialist-completed.md`), and the GitHub App intake route read end to end against real GitHub (`docs/records/live-runs/2026-12-06-github-intake-route.md`). What those runs did not exercise is named where it belongs: the dependency specialist and the conditional reviewer have not run in a live run, because the fixture gives them nothing to work on. Everything below is implemented, integrated and covered by tests; what each package still owes is named. Three checks need a real deployment and are Phase 5 work items in the roadmap table below: O2 the dedicated analyzer host with rootless OCI isolation verified on it, O3 the backup and restore drill against a real deployment, and O4 wiring a real S3 bucket.

| Package | Recorded implementation | Remaining engineering work |
|---|---|---|
| P2 | Accounts, projects, ZIP, purge, UI | None open. The reset-confirm screen and the full journey are built and covered (#207). |
| P3 | Source index, Semgrep, OSV, internal checks, reports | Tool errors are classified and Semgrep `PartialParsing` and `Timeout` keep valid results as a coverage limitation (`test_tool_error_policy.py`). A failed sandbox start is retried once and then fails closed (`test_sandbox_start_retry.py`). Open: the OSV ecosystem-data gaps, which E5 in Phase 2 closes with a refresh, and the Semgrep exit 2 on loaded CI runners, which E4 in Phase 3 measures and decides (gaps.md). |
| P4 | BYOK, provider adapters, budgets | Provider failure paths are covered by the outage tests (`test_d4_outage.py`). The privacy decisions are recorded in ADR-019; region and hosting are O2-O4 in Phase 5. |
| P5 | Specialists, reviewer, persisted activity, model opt-in | Covered offline (`test_d5_specialists.py`), and live: `2026-12-06-live-run-specialist-completed.md` records a scan in which the source specialist completed and the claim it read was `validated` at E3. `CAP-WK-001-express-session` is `supported`, which is what makes E3 reachable (validation-ceiling.md). The live run that also exercises the reviewer and the dependency specialist is E2 in Phase 3, and promotion of the other nine capabilities is E3. |
| G1 | GitHub App, pinned commit, ZIP parity | Both halves have run against real GitHub on 6 Dec 2026. The App client path: 3 live tests (installation read-only and active, a pinned snapshot fetched and normalised, an unknown ref reported). The API intake route: the app running against a containerised database registered the real installation and imported a real repository at a real commit through `POST /v1/projects/{id}/github-intakes`, with the idempotent replay and the byte reuse (`docs/records/live-runs/2026-12-06-github-intake-route.md`). |
| Q1 | Parallel analysis, Chromium checks, CI | The SEC-002, SEC-004 and SEC-010 gaps are closed by the tests added on 5 December. Accessibility is a manual audit; no automated check runs. |

Recorded real source-model journey: OpenRouter development-only path, 2 calls, one static finding with one model note, AGT-002 skipped because no lockfile, AGT-003 invalid output, partial result. This establishes a real integration path, not full specialist collaboration. See [live record](records/live-runs/2026-12-05-first-scan-with-source-shown-nemotron.md).

Migration head recorded at 0023; a local 0021→0020→0021 rollback was recorded with 56 rows preserved. CI is not recorded in this snapshot; read the Actions runs for the commit you care about.

### Immediate defects
1. Semgrep partial parsing and timeouts no longer fail the review (coverage limitation, valid results kept); unavailable OSV ecosystem data may still fail the entire review. A Semgrep exit 2 on CI runners still fails a run and its cause is unknown (see gaps.md and the measured rate in ci-failures/2026-12-05-semgrep-exit-2.md); E4 in Phase 3 carries the measurement and the decision it triggers. `ToolFailure` carries the tool id and its log line names it.
2. A failed sandbox start is now retried once and then fails closed as `sandbox_unavailable` (Z2, `test_sandbox_start_retry.py`). Per-task resource limits on a real analyzer host are O2 in Phase 5.
3. One live journey now exists: a scan in which the source specialist completed and its claim was validated, with the report committed as evidence. The reviewer schema, the dependency specialist path, provider errors, cancellation and budget persistence are covered offline and have still not run together in one live run, which is E2 in Phase 3.
4. Code and config alignment with the revised Blueprint landed with the project cleanup (#204): registry states, profile metadata, CI and Makefile.

Phases 2 to 5 are where the rest of the work sits: Phase 2 carries the three Phase 1 follow-ons above and E5; Phase 3 carries E1 to E4, starting with the Blueprint's E1; Phase 5 carries O1–O4. See the roadmap table below.

## Roadmap

The [Blueprint](blueprint/README.md) owns product scope. This tracker records engineering implementation and integration. Status is based on the repository at `7203409f` (7 December 2026). The snapshot above and the live runs it cites are dated 6 December 2026 and are left as they were written; the tables below were re-read against that commit, and where the tree now says something different it is listed under [what the re-read found](#what-the-re-read-found) rather than written over. Nothing was executed for this page, so the live runs, the Actions results, the rollback drill and the accessibility audit are what their own records say and no more.

### What the re-read found
Read against the tree at `7203409f`, without running anything.

- Every file and test this page cites is there: the three live-run records, the Semgrep exit-2 record, `test_tool_error_policy.py`, `test_sandbox_start_retry.py`, `test_d4_outage.py`, `test_d5_specialists.py`, `test_code_index_duplicate_edges.py`, `test_validation_ceiling.py`, and the three foundation pages.
- The migration head is 0026, not the 0023 recorded above. The 0021 to 0020 to 0021 rollback is a record of that schema, not of the head, and no rollback of the head is recorded.
- Migration head at 8 December 2026 is 0029. The 0023 of the first snapshot and the 0026 of the second were the heads of those moments; 0027, 0028 and 0029 came after the second snapshot and no line here described them. Nothing was rolled back at the head.
- Migration head at the audit snapshot of 12 December 2026 is 0037, `0037_finding_dispositions.py`, which adds `finding_dispositions`. The head is whatever `backend/migrations/versions/` holds; the dated heads below are the heads of those moments and are left as written.
- Migration head at 9 December 2026 is 0030, which adds the check `ck_accounts_username_shape` (a username is NULL or 3 to 32 lowercase letters, digits, periods, dashes or underscores, starting with a letter or digit: the rule `identity.service.normalise_username` already applies). It is added NOT VALID and then validated, so a row that breaks the rule fails the migration and no username is edited. No production data was available to test against; run `SELECT count(*) FROM accounts WHERE username IS NOT NULL AND username !~ '^[a-z0-9][a-z0-9_.-]{2,31}$'` before applying it to a real database.
- The capability records were 24 `implemented` and one `supported`, `CAP-WK-001-express-session`, at the 8 December
  read; the 9 December line below carries the count the tree held at that read. E3 names nine records to promote; the tree now carries more families than that list, WK-025 secrets and WK-026 Dockerfile root user among them, so what E3 covers needs re-scoping before it is worked.
- The advisory refresh exists as code: `scripts/advisory_snapshot.py`, the weekly `advisory-refresh` workflow, and a report body that names each ecosystem's advisory snapshot version, export date and digest in its limitations. The P3 row and immediate defect 1 still say the snapshot is one dated export with no refresh, and that missing OSV ecosystem data may fail a whole review. Both statements are older than the code. Whether that closes E5 is a status decision, not a re-read.
- Capability records at 10 December 2026, counted from `support_state` in `catalog/checks/*/check.json` at `53630c7c`: 65 records over 40 concepts, 45 `implemented` and 20 `supported`. The line below is the count at 9 December and is left as written.
- Capability records at 9 December 2026, counted from `support_state` in `catalog/checks/*/check.json` at `8b3be7c` plus the BE-04 batch: 30 records, 25 `implemented` and 5 `supported` (`CAP-WK-001-express-session`, `CAP-WK-002-pypi-lockfile`, `CAP-WK-016-cors-any-origin-credentials`, `CAP-WK-017-npm-non-registry-dependency`, `CAP-WK-025-aws-access-token`). The 24 and 1 above were the count at `7203409f` and are left as written. This line counts files; it does not say which promotions E3 has closed, and E3 is not edited here.
- CI is no longer unrecorded: one workflow, a `changes` job that decides which areas a change touches, `ci-required` as the only required check, the analyzer end-to-end job with its accounting job, the image scan inside the docker build, and the repository checks. The line above the roadmap that says CI is not recorded in this snapshot stays true of 6 December.

Not re-checked, because it needs a run: what the live runs actually did, the Actions results, the rollback drill and the accessibility audit.

The five phases, named as the [Blueprint](blueprint/README.md) names them.

| Phase | Status | Scope |
|---|---|---|
| Phase 1 | Delivered: both proofs closed on 6 December (a live run where the source specialist completed and its claim was validated, and the GitHub App intake route against real GitHub). The dependency specialist and the reviewer have not run live | The review product: one person's project, a pinned source, a review that runs, and a report that cites its evidence |
| Phase 2 | Delivered | The engine: the detection catalogue, the tools, the evidence adjudication, the coverage, the model layer and its specialists |
| Phase 3 | Not built, except where an item says otherwise: E3 capability promotion is under way and E4 is partly measured | Evidence beyond the source tree - API assets, contracts, imported observations, policies and verified links - and the engine's own proof work, plus the SARIF export |
| Phase 4 | Not built, except where an item says otherwise | The finding lifecycle and action: comparison between reviews, Ask TraceX, patch preview, an approved GitHub draft PR and the comparable recheck |
| Phase 5 | Not built, except where an item says otherwise | Live targets, deferred until a customer asks and signs a target grant; schedules; the operator's break-glass; and the deployment that makes it real |

Capability promotion is Phase 3 work, not a phase: authorized dynamic analysis, delivered in four pull requests: step zero with scope 5.1, then 5.2, then 5.3. As it stood on 10 December: step zero and scope 5.1 merged on `main` at `53630c7c`, scope 5.2 open in its own pull request, and the counts read at that moment - 65 capability records over 40 concepts, 20 `supported` and 45 `implemented`. Scope 5.2 merged that evening (PR #320, `7edb874d`) and closed the catalogue phase at 50 concepts, which is what the registry holds now: 78 records over 50 concepts, 75 rules, 20 `supported` and 58 `implemented`. Scope 5.3 was dropped by the owner rather than left to start, as `docs/records/phase5-close.md` records.

### Work packages
| Task | phase | Depends | Owner role | Deliverable / acceptance evidence |
|---|---|---|---|---|
| P1 | Phase 1 | none | Architecture/Platform | spikes, exact versions, contracts, schema, license and isolation decisions |
| P2 | Phase 1 | P1 | Web/Backend | React shell, email and password sign-in, private projects, uploads; TEST-001/002/015 |
| P3 | Phase 1 | P2 | AppSec/Backend | ZIP-to-report deterministic pipeline, catalog, tools, code index, risk; TEST-005/006 |
| P4 | Phase 1 | P1 | AI/Backend | model gateway, BYOK, profiles, budget; TEST-003 |
| P5 | Phase 1 | P3/P4 | AI/Backend | controlled specialists, validation, activity and partial recovery; TEST-004/006 |
| G1 | Phase 1 | P3 | Integrations | GitHub read-only parity and revoked access tests |
| Q1 | Phase 1 | P5 | QA/Platform | concurrency, cache, security and frontend regression |
| E1 | Phase 3 | P5/G1/Q1 | API/AppSec | OpenAPI and imported evidence; TEST-007 |
| E2 | Phase 3 | P5 | AI/AppSec | a live run with the conditional reviewer and the dependency specialist: a fixture carrying a lockfile and a `needs_review` candidate, one run in which AGT-002 executes and AGT-003 reviews, its report committed as evidence |
| E3 | Phase 3 | P5 | AI/AppSec | capability promotion, one capability at a time, closed for the twenty capabilities that carry `supported` at 10 December 2026 and continuing for the rest. The bar a promotion meets is the same for every one of them: a positive fixture the rule fires on, a clean, a fixed and a near-miss tree it stays quiet on, a scan record under `docs/records/live-runs/`, and a stated limitation. Since `faa35b34` the registry refuses `integrated`, `functionally_verified` or `supported` without those four trees and that scan record, so the bar binds at load time and not only in the test suite. The nine records the earlier wording named were the first batch, not the scope: WK-025's secrets, the Kubernetes and cloud settings and the cookie and debug families have all been promoted past it |
| E4 | Phase 3 | P3/Q1 | QA/Platform | the Semgrep exit-2 flake: finish the pre-registered 300-shard measurement after `2442a4a7` (44 counted), apply the condition it states, and diagnose from the logged facts if it recurs |
| E5 | Phase 2 | P3 | AppSec/Platform | the OSV advisory refresh: a scheduled refresh that records its snapshot date and model version, and a report that names the snapshot's date, replacing the single dated export |
| P6 | Phase 3 | E1 | AppSec/AI | verified policies, cross-artifact links; TEST-008 |
| T1 | Phase 4 | P6 | AI/Web | read-only Ask TraceX and citations; TEST-008 |
| C1 | Phase 4 | T1 | Backend/Web | history, dispositions, notifications (withdrawn by the owner 12 December 2026) and PDF; TEST-009/015 |
| F1 | Phase 4 | C1 | AppSec/Backend | patch preview, separate copy, comparable recheck; TEST-009 |
| F2 | Phase 4 | F1 | Integrations | separate write approval, idempotent PR and merge verification; TEST-009 |
| D1 | Phase 5 | F2 | Platform/Security | target grant and separate lab runtime; TEST-010/012 |
| D2 | Phase 5 | D1 | AppSec/Backend | bounded authorized live integration and lab fixtures; TEST-010 |
| M1 | Phase 5 | D2 | Platform/Backend | schedules and advisory refresh; TEST-011 |
| TM1 | Phase 5 | C1/D2 | Backend/Security | team roles, invitations, revocation (withdrawn by the owner 12 December 2026); TEST-011/012 |
| X1 | Phase 5 | P3/E1 | AppSec/AI | integrated language/provider packs; document unsupported candidates |
| O1 | Phase 5 | M1/TM1/X1 | Platform/QA | operational readiness and recovery: queue limits, rollback, cumulative regression; TEST-014 |
| O2 | Phase 5 | P3/Q1 | Platform/Security | the dedicated analyzer host: provisioned, the rootless OCI backend chosen and recorded, and cgroup memory and pid limits observed on it; proof is the isolation suite and a real Semgrep scan run on that host |
| O3 | Phase 5 | P2/O2 | Platform/Backend | the backup and restore drill: a backup of a real deployment restored into a fresh one, row counts and byte digests compared; proof is the recorded drill |
| O4 | Phase 5 | P3 | Platform/Backend | the production object store: a real S3 bucket with versioning and an IAM policy, the adapter exercised against it, and the app constructing it in that deployment; proof is the adapter's contract tests against that bucket |
Every task has planned/in_progress/blocked/reviewed/done state. Done records implemented behavior, integration tests and updated documentation. Parallel work follows technical dependencies.


### Current work
- P2: project lifecycle, upload, account and UI paths implemented, including the password-reset completion screen (#207).
- P3: deterministic pipeline and inventory implemented; tool errors are classified and partial reports are preserved. The Semgrep exit-2 flake on loaded CI runners is open and is E4 in Phase 3 (known gaps); the advisory snapshot is one dated export with no refresh, which is E5.
- P4: four provider adapters and shared budgets implemented; provider failure paths are covered by the outage tests. The privacy decisions are recorded in ADR-019; region and hosting are O2-O4 in Phase 5.
- P5: specialists, reviewer, validation and activity integrated and covered offline; the live run in which a specialist completes and its claim is validated is closed (live-runs/2026-12-06-live-run-specialist-completed.md). The live run that also exercises the reviewer and the dependency specialist is E2 in Phase 3, with the fixture it needs (validation-ceiling.md).
- G1: read-only intake and ZIP parity implemented. Both halves have run against real GitHub on 6 Dec 2026: the App client path (3 live tests, see [GitHub live check](foundation/github-live-check.md)) and the API intake route on top of it, which read a real repository at a real commit through `POST /v1/projects/{id}/github-intakes` ([intake route record](records/live-runs/2026-12-06-github-intake-route.md)).
- Q1: bounded parallel execution, concurrency and Chromium checks recorded; the SEC-002, SEC-004 and SEC-010 gaps are closed by the tests added on 5 December. Accessibility is a manual audit with no automated check (known gaps).

Phase 5 carries the three checks that need a real deployment, as work: O2 the dedicated analyzer host with rootless OCI isolation verified on it, O3 the backup and restore drill against a real deployment, and O4 wiring a real S3 bucket. Each names what it needs and what proves it in the work packages above.

See the phase tables above for evidence and [known gaps](gaps.md) for detailed engineering defects. Phase completion means implemented behavior, integration, relevant functional tests and updated documentation. No dates or owners are assumed.

## Phase 1

Status: Delivered, as the roadmap table above says. The two follow-ons this section used to leave open - the live run for
the reviewer and the dependency specialist - are work in Phase 3 as E2, not work left in Phase 1.

| Task | Phase | Depends | Owner role | Deliverable / acceptance evidence |
|---|---|---|---|---|
| P2 | Phase 1 | P1 | Web/Backend | React shell, email and password sign-in, private projects, uploads; TEST-001/002/015 |
| P3 | Phase 1 | P2 | AppSec/Backend | ZIP-to-report deterministic pipeline, catalog, tools, code index, risk; TEST-005/006 |
| P4 | Phase 1 | P1 | AI/Backend | model gateway, BYOK, profiles, budget; TEST-003 |
| P5 | Phase 1 | P3/P4 | AI/Backend | controlled specialists, validation, activity and partial recovery; TEST-004/006 |
| G1 | Phase 1 | P3 | Integrations | GitHub read-only parity and revoked access tests |
| Q1 | Phase 1 | P5 | QA/Platform | concurrency, cache, security and frontend regression |

Use the [Blueprint](blueprint/07-delivery.md) for detailed requirements. Record implementation, actual functional tests, integration and limitations in the roadmap table above.

## Phase 2

Status: Delivered. The engine's remaining item was the OSV advisory refresh (E5), which exists as code: `scripts/advisory_snapshot.py`, the weekly `advisory-refresh` workflow, and a report body that names each ecosystem's snapshot version, export date and digest.

The work that follows from it, and where it lives: a live run for the reviewer and the dependency specialist (E2, Phase 3), capability promotion (E3, Phase 3), the Semgrep exit-2 measurement (E4, Phase 3), and the OSV advisory refresh (E5, Phase 2, above).

| Task | Phase | Depends | Owner role | Deliverable / acceptance evidence |
|---|---|---|---|---|
| E5 | Phase 2 | P3 | AppSec/Platform | the OSV advisory refresh |

### What each item needs, and what proves it

| Task | What it needs | How it is proven |
|---|---|---|
| E5 | an advisory source that can be fetched again (the OSV export) and a place to record the snapshot's date and model version | a refresh that produces a new dated snapshot, a report that names the snapshot's date in its limitations, and [dependency-scan](foundation/dependency-scan.md) recording the refresh path instead of one export |

Use the [Blueprint](blueprint/07-delivery.md) for detailed requirements. Record implementation, actual functional tests, integration and limitations in the roadmap table above.

## Phase 3

Status: In progress, and not built except where an item says otherwise. E3 capability promotion is under way, one capability at a time, and E4 is partly measured; E1, E2, P6 and S1 are not built.

| Task | Phase | Depends | Owner role | Deliverable / acceptance evidence |
|---|---|---|---|---|
| P6 | Phase 3 | E1 | AppSec/AI | verified policies, cross-artifact links; TEST-008 |
| E1 | Phase 3 | P5/G1/Q1 | API/AppSec | OpenAPI and imported evidence; TEST-007 |
| E2 | Phase 3 | P5 | AI/AppSec | a live run with the conditional reviewer and the dependency specialist |
| E3 | Phase 3 | P5 | AI/AppSec | capability promotion, one capability at a time |
| E4 | Phase 3 | P3/Q1 | QA/Platform | the Semgrep exit-2 flake measured and decided |

Use the [Blueprint](blueprint/07-delivery.md) for detailed requirements. Record implementation, actual functional tests, integration and limitations in the roadmap table above.

### What each item needs, and what proves it

| Task | What it needs | How it is proven |
|---|---|---|
| E1 | the OpenAPI and imported-evidence work of the Blueprint (REQ-011) | TEST-007 |
| E2 | a fixture that carries a lockfile, so the dependency specialist has an advisory to read, and a `needs_review` candidate, so the reviewer has a candidate that is not already validated; a ready model connection with code sharing on | one recorded live run in which AGT-002 executes and AGT-003 reviews, its report JSON committed beside the record, and the record linked from [validation-ceiling](foundation/validation-ceiling.md). The 6 December run closed the specialist half only: the reviewer skipped because the only candidate validated, and the dependency specialist skipped because the fixture has no lockfile |
| E3 | per capability: a stated limitation, a positive fixture that yields the weakness in CI, a clean fixture that yields nothing, and its test references. WK-002, WK-003 lifecycle and WK-003 unpinned range have no `limitations` block yet, so they need one written first; the other six have it | each promotion moves one record from `implemented` to `supported`, with [validation-ceiling](foundation/validation-ceiling.md) recording what moved and on what evidence and `backend/tests/test_validation_ceiling.py` updated in the same change. The nine are WK-002, WK-003 lifecycle, WK-003 unpinned range, WK-014, WK-015, WK-016, WK-017, WK-018 and WK-019. A weakness with no family predicates cannot reach E3 whatever its state, so predicates are part of the same item |
| E4 | the shard jobs the pre-registered condition asks for: 300 after `2442a4a7`, of which 44 have been counted (about 15 percent) | the completed count in [ci-failures/2026-12-05-semgrep-exit-2.md](records/ci-failures/2026-12-05-semgrep-exit-2.md) and the decision it triggers: fewer than 8 hits keeps `--jobs 1`, otherwise it is reverted. If exit 2 recurs first, the logged facts line (exit code, elapsed, peak RSS, stderr class) is the diagnosis input |

## Phase 4

Status: Not built, except where an item says otherwise; implementation not established by this snapshot.

| Task | Phase | Depends | Owner role | Deliverable / acceptance evidence |
|---|---|---|---|---|
| C1 | Phase 4 | T1 | Backend/Web | history, dispositions, notifications (withdrawn by the owner 12 December 2026) and PDF; TEST-009/015 |
| F1 | Phase 4 | C1 | AppSec/Backend | patch preview, separate copy, comparable recheck; TEST-009 |
| F2 | Phase 4 | F1 | Integrations | separate write approval, idempotent PR and merge verification; TEST-009 |
| T1 | Phase 4 | P6 | AI/Web | read-only Ask TraceX and citations; TEST-008 |

Use the [Blueprint](blueprint/07-delivery.md) for detailed requirements. Record implementation, actual functional tests, integration and limitations in the roadmap table above.

## Phase 5

Status: Not built, except where an item says otherwise; implementation not established by this snapshot. O1 is the operational package; O2, O3 and O4 are the
three checks that need a real deployment, written as work with what each needs and what proves it.

| Task | Phase | Depends | Owner role | Deliverable / acceptance evidence |
|---|---|---|---|---|
| D1 | Phase 5 | F2 | Platform/Security | target grant and separate lab runtime; TEST-010/012 |
| D2 | Phase 5 | D1 | AppSec/Backend | bounded authorized live integration and lab fixtures; TEST-010 |
| M1 | Phase 5 | D2 | Platform/Backend | schedules and advisory refresh; TEST-011 |
| TM1 | Phase 5 | C1/D2 | Backend/Security | team roles, invitations, revocation (withdrawn by the owner 12 December 2026); TEST-011/012 |
| X1 | Phase 5 | P3/E1 | AppSec/AI | integrated language/provider packs; document unsupported candidates |
| O1 | Phase 5 | M1/TM1/X1 | Platform/QA | operational readiness and recovery: queue limits, rollback, cumulative regression; TEST-014 |
| O2 | Phase 5 | P3/Q1 | Platform/Security | the dedicated analyzer host with rootless OCI isolation verified on it |
| O3 | Phase 5 | P2/O2 | Platform/Backend | the backup and restore drill against a real deployment |
| O4 | Phase 5 | P3 | Platform/Backend | the production object store, a real S3 bucket wired into the deployment |

### What each deployment item needs, and what proves it

| Task | What it needs | How it is proven |
|---|---|---|
| O2 | a host to run the analyzer on, the rootless OCI backend choice recorded (ADR-040), and cgroup delegation for memory and pid limits on that host | the isolation suite and a real Semgrep scan run on that host, with the cgroup memory and pid limits observed rather than assumed. What is verified today is CI on a GitHub-hosted Linux runner only |
| O3 | a real deployment with backups taken on a schedule | a restore from a backup into a fresh deployment, with row counts and byte digests compared against the source, and the drill recorded |
| O4 | a real S3 bucket with versioning configured and an IAM policy that grants only what the app needs | the S3 adapter's contract tests run against that bucket (versioning, IAM, eventual consistency), and the deployment constructing the S3 adapter instead of the local one |

Use the [Blueprint](blueprint/07-delivery.md) for detailed requirements. Record implementation, actual functional tests, integration and limitations in the roadmap table above.
