# TraceX — Delivery

**Design baseline.** Owns the five phases, the work items, what done means, the gaps between the design and the build,
and the rule that keeps this chapter and the code from drifting apart. [Index](README.md).

## The five phases

Phases 1 and 2 are the design the work was done against, and they are delivered. Phases 3, 4 and 5 are the design still
to be built; each item says whether it exists.

| Phase | Design | State |
|---|---|---|
| 1 | The review product: one actor's project, a pinned source, a review that runs and a report that cites its evidence | delivered |
| 2 | The engine: the catalogue, the tools and the sandbox, evidence adjudication, coverage, the model layer and its specialists | delivered |
| 3 | Evidence beyond the source tree, the engine's proof work, and the SARIF export | specified, not built |
| 4 | The finding lifecycle and action: comparison, Ask TraceX, patch preview, an approved GitHub draft PR, the recheck | specified, not built |
| 5 | Live targets (deferred), schedules, the operator's break-glass, and the deployment | specified, not built |

A phase is done when its items are implemented, integrated, covered by the tests its item names, and recorded. Done is a
statement about behaviour, not a date.

## Phase 1 — the review product

| Item | Design | Evidence in the repository |
|---|---|---|
| P1 Foundation | settings, schema, migrations, contracts, runtime, the decision records | `backend/src/tracex/core/`, `backend/migrations/`, `contracts/openapi/`, `docs/adr/` |
| P2 Web and identity | the React shell, sign-in and sign-out, private projects, uploads, the restore window | `frontend/src/`, `backend/src/tracex/modules/identity/`, `backend/tests/test_authorization_matrix.py` |
| P3 Deterministic review | the ZIP-to-report pipeline, the inventory, the report and its exports | `backend/src/tracex/engine/`, `modules/ingestion/`, `modules/reviews/`, `backend/tests/test_pipeline_e2e.py` |
| P4 Model gateway | BYOK connections, verification, budgets, the static fallback | `backend/src/tracex/agents/models/`, `modules/model_connections/`, `backend/tests/test_d4_outage.py` |
| P5 Specialists | the three profiles, validation, persisted activity, partial recovery | `backend/src/tracex/agents/`, `engine/recovery.py`, `backend/tests/test_d5_specialists.py` |
| G1 GitHub intake | the App, the pinned commit, ZIP parity | `modules/github_intake/`, `backend/tests/test_github_zip_parity.py` |
| Q1 Quality and operations | parallel analysis, health and alerts, the compose stack, the CI pipeline | `.github/workflows/ci.yml`, `compose.yaml`, `backend/src/tracex/worker/`, `docs/operations.md` |
| Finding dispositions | the owner's judgement on a finding, append-only, with an expiry for accepted risk ([ADR-051](../adr/051-a-finding-can-be-dispositioned.md)) | `modules/findings/dispositions.py`, migration 0037, `backend/tests/test_finding_dispositions.py` |
| The PDF | the stored report as a short printed form ([ADR-044](../adr/044-a-report-served-is-the-stored-report-minus-unprovable-blocks.md)) | `infrastructure/render/pdf.py`, `backend/tests/test_report_pdf.py` |
| Tool-run detail | the owner can list a review's tool runs and read the raw output a tool kept, inside the raw-diagnostic window ([ADR-052](../adr/052-the-owner-can-read-a-tool-s-raw-output.md)) | `api/routes/diagnostics.py`, `backend/tests/test_be04_owner_paths.py` |
| The operator boundary, application half | no route returns another account's material, and no route exists outside the policy table | `security/authz_matrix.py`, `backend/tests/test_authorization_matrix.py` |

**Done means** a person can register, create a project, add a ZIP or a GitHub revision, run a review, watch it, and read a
report whose every finding points at a file, a line and a digest, with the coverage saying what was not read. It is proven
by the real-backend journeys in `frontend/e2e/` and by the traceability rows for REQ-001 to REQ-010 and REQ-022 to
REQ-028.

## Phase 2 — the engine

| Item | Design | Evidence in the repository |
|---|---|---|
| The catalogue | one folder per check, its record, its rules, its four fixture kinds, its config by digest | `catalog/checks/`, `backend/src/tracex/deterministic/catalog.py`, `backend/tests/test_check_folder_rules.py` |
| The registry | validation at load, the promotion bar enforced at load | `backend/tests/test_catalog_promotion.py`, `test_registry_manifests.py` |
| The tools | seven definitions, pinned versions, adapters inside the sandbox | `catalog/tools/`, `sandbox/`, `backend/tests/test_tool_error_policy.py` |
| The sandbox | no network, bounded resources, bubblewrap or rootless Podman | `sandbox/runner/`, `sandbox/tests/test_isolation.py`, and the `isolation` job in `.github/workflows/ci.yml` |
| Evidence adjudication | families as predicates, evidence levels, append-only decisions | `deterministic/adjudicate/`, `backend/tests/test_r15_gate.py` |
| Coverage | one writer, per check and per target, with a reason for every non-run | `modules/reviews/coverage.py`, `backend/tests/test_coverage_rows.py`, `test_one_coverage_writer.py` |
| The seam | one interface for model work, a pinned connection, consent read at dispatch | `seam.py`, `bootstrap/model_seam.py`, `backend/tests/test_backend_boundaries.py` |
| Advisories | pinned snapshots per ecosystem, a scheduled refresh that records its dates | `catalog/advisories/`, `scripts/advisory_snapshot.py`, `.github/workflows/advisory-refresh.yml` |
| Taxonomy | CWE, Top 25, OWASP, ASVS as data the coverage joins through | `catalog/taxonomies/`, `backend/tests/test_taxonomies.py` |

**Done means** the engine loads one catalogue and nothing else, a check that claims a state has the fixtures and the scan
record that state requires, every run publishes a coverage row per check per target, and a model failure leaves the
deterministic result intact. It is proven by the tests named above and by the generated coverage page in
[security](../security.md).

## Phase 3 — evidence beyond the source tree, and the engine's proof work

| Item | Design | State |
|---|---|---|
| E1 API evidence | a URL registers an asset and nothing more; an OpenAPI contract with local references only; a sanitized imported observation with its source, capture time and environment | not built |
| The naming split | a run's observation and a customer's imported observation are two records with two names, never one table with a flag | not built; the design fixes the name before the table exists |
| P6 Policies and links | an internal policy, verified cross-artifact links, an access-policy specialist | not built |
| E2 The live specialist run | one recorded review in which the dependency specialist and the conditional reviewer both execute | not built |
| E3 Promotion | each `implemented` check earns `supported` with its four fixtures, its limitation and a recorded scan | in progress; the bar is enforced, the promotions are not complete |
| E4 The Semgrep measurement | the pre-registered shard measurement finished and its condition applied | partly; the counts so far are in the CI-failure record |
| S1 SARIF | an export of the stored report that a repository's code scanning can ingest | not built |

**Done means** a project can attach a contract and observations and the report separates declared from observed and says
which is stale; every check that claims `supported` has its evidence; E2 and E4 have their records; and a SARIF file
exported from a review matches that review's JSON export.

## Phase 4 — the finding lifecycle and action

| Item | Design | State |
|---|---|---|
| C1 Comparison | two compatible reviews compared, with new, existing and no-longer-observed, and incompatibility made explicit | partly built: the lifecycle and the comparison against the previous round of the same asset exist (`backend/src/tracex/modules/findings/lifecycle.py`, wired at `backend/src/tracex/engine/stages/publish.py:301-302`), which gives every finding `new`, `persisting`, `reopened`, `not_observed` or `not_comparable`; not built: choosing the pair to compare, a review-level verdict that the two are compatible at all, and the screen |
| Ask TraceX | a read-only panel over a saved report that cites evidence or abstains, with its own budget | not built |
| F1 Patch preview | a scoped diff against an exact base, applied to a separate copy, with a comparable recheck | not built |
| F2 GitHub fixes | a separate write grant, an approval bound to the repository, branch, base commit and diff, an idempotent retry, and merge distinguished from verified | not built |

**Done means** a customer can see what changed between two reviews, ask about a report and get an answer that cites it, and
take a fix from proposal to a draft pull request without TraceX writing anything without a current approval.

## Phase 5 — live targets, schedules, the operator and the deployment

| Item | Design | State |
|---|---|---|
| D1/D2 Live review | a target grant with scope and expiry, a separate lab runtime, deny-by-default egress, a stop control, and a bounded plan | deferred until a customer asks for it and signs a target grant |
| M1 Schedules | a schedule that rechecks authorization at the trigger and before the action | not built |
| OP1 Break-glass | one named procedure that records who, when, why and which project, and the owner's view of that record | not built |
| O2 Analyzer host | the rootless backend chosen and recorded, cgroup memory and pid limits observed on the host, the isolation suite and a real scan run there | not built; verified in CI on a hosted runner only |
| O3 Restore drill | a backup of a real deployment restored into a fresh one, row counts and digests compared | not built |
| O4 Object store | a real bucket with versioning and an IAM policy, the adapter exercised against it, the app constructing it | not built; the S3 adapter exists and is tested against an in-memory client |
| X1 Expansion | new languages, frameworks and providers under the same bar | continuous, one check at a time |
| A customer-held key | the change that would close the operator's residual risk: a key the operator does not hold, unwrapped in a trust domain the operator does not control | not built; the design names it and its cost |

## Gaps between the design and the build

The design is the reference and the build is measured against it. This section lists only what the build does not yet do:
each line names the design, what the build delivers instead, and where the gap is recorded. Delivered work is not a
divergence - an item that ships is an item of its phase, listed above as though it had always been planned there.

| The design | What the build delivers | Recorded |
|---|---|---|
| Backups expire after 35 days | nothing in this repository takes or expires a backup | [gaps](../gaps.md); the deployment's |
| The purge and the maintenance pass run under the statement bound | both run under the 15-second default, and one project's purge has not been measured against it | [gaps](../gaps.md) |
| Severity comes from CVSS v4, with a missing mandatory metric named rather than guessed | the severity is the reviewed weakness record's `default_severity`, and the assessment is written with no score, no vector and no CVSS version | [gaps](../gaps.md); the owner decides whether to withdraw the claim or implement CVSS |
| Artifacts are encrypted at rest with a key held in the deployment's secret store | the bytes are written as they are: the local store writes them in plaintext and the S3 adapter sets no server-side encryption | [gaps](../gaps.md); a phase 5 decision |
| Weakness ids WK-017 to WK-032 keep the numbers an earlier design chapter gave them | the catalogue's ids stand and are not renumbered, because findings, rules and records already carry them | [gaps](../gaps.md) |

## Withdrawn by the product owner

Two requirements were withdrawn on 12 December 2026. They are not gaps and not future work; the product does not do
them, and nothing replaced them.

| Requirement | Why |
|---|---|
| Notifications on review completion (REQ-015) | a review is read where it is made; there is no delivery path, no preference and no publish hook |
| Team roles, invitations and a role matrix (REQ-020, TRX-17) | one actor owns their own projects; the operator sits above the platform, not inside a customer's project |

## Stories

The stories the work was organised by, kept so a reference to one still resolves. A story that belongs to a withdrawn
requirement is withdrawn with it.

| Story | In one line | Requirement | Phase |
|---|---|---|---|
| TRX-01 | Sign in and see my projects in a sidebar | REQ-001 | 1 |
| TRX-02 | Create and switch projects | REQ-002 | 1 |
| TRX-03 | Upload a ZIP and run a review | REQ-003, REQ-006 | 1 |
| TRX-04 | Connect an AI provider | REQ-005 | 1 |
| TRX-05 | See what the review is doing and which specialists ran | REQ-007 | 1 |
| TRX-06 | Understand the result and what to do next | REQ-009, REQ-010 | 1 |
| TRX-07 | Review a specific GitHub revision | REQ-004 | 1 |
| TRX-08 | Inspect the review's actual execution | REQ-023 | 1 |
| TRX-09 | Attach an API asset, an observation or a contract | REQ-011 | 3 |
| TRX-10 | Link policy information to the source it applies to | REQ-012 | 3 |
| TRX-11 | Ask about a selected report | REQ-013 | 4 |
| TRX-12 | Compare two reviews and track findings | REQ-030 | 4 |
| TRX-13 | Share a report or export it | REQ-014, REQ-029 | 1, 3 |
| TRX-14 | Inspect a diff for a supported finding and approve a copy | REQ-016 | 4 |
| TRX-15 | Approve a specific diff and send it for review | REQ-017 | 4 |
| TRX-16 | Review more frameworks or choose another provider | REQ-021 | 5 |
| TRX-17 | Share a project with teammates | withdrawn | - |
| TRX-18 | See which checks were applicable and what supports each finding | REQ-006, REQ-009 | 1 |
| TRX-19 | Learn about new advisories for a reviewed dependency inventory | REQ-031 | 2 |
| TRX-20 | Locate a potential exposed secret in an authorized snapshot | REQ-009 | 1 |
| TRX-21 | Authorize a bounded live review | REQ-018 | 5 |
| TRX-22 | Schedule a review | REQ-019 | 5 |
| TRX-23 | Recover the platform and prove it | REQ-027, REQ-032 | 5 |
| TRX-24 | See the source inventory, its symbols and its routes | REQ-024 | 1 |
| TRX-25 | Trust the registry and the pinned knowledge | REQ-025 | 1 |
| TRX-26 | Use a web app built on the generated contract | REQ-026 | 1 |

## Traceability

One row per requirement, in [traceability](../requirements-traceability.md), naming the module or the test file that
proves it, with a status of proved, partial or unproven. `scripts/check_traceability.py` checks the shape of that table
and nothing else: that every requirement in this chapter and in the product chapter has a row, that a row names a
requirement and a file that exist, that its status is one of the three, and that an `unproven` row names the gap ledger it is
recorded in. It does not read the body of the test a row points at, so a row can name a test that does not prove the claim;
that is what reading the row is for.

That is the mechanism that keeps this chapter honest: a phase 1 or 2 item is a claim, and a claim without a row that names
its proof is a claim this repository does not accept.

## Change control

The blueprint is the design, and it changes when the design changes. A restructure that follows the code - the wording of
a chapter catching up with a decision already taken - is allowed and is what this version is. A change to what the product
does is the product owner's, and it lands here with its requirement and its ADR.

A divergence found between this chapter and the code is resolved one of three ways: the code is corrected to the design, the
design is corrected with a dated decision, or the difference is recorded in the gap ledger with the work item that closes
it. What does not happen is a chapter quietly rewritten to describe whatever the tree happens to hold.
