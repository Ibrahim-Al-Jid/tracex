# TraceX — Delivery

**Design baseline.** Owns the four phases, the work items, what done means, the gaps between the design and the build,
and the rule that keeps this chapter and the code from drifting apart. [Index](README.md).

## The four phases

Phases 1, 2 and 3 are the design the work was done against, and they are delivered. Phase 4 is the design still to be
built; its item rows say what exists of it. Each item row is the state of that item, and the cell above it summarises the
rows rather than deciding anything of its own.

| Phase | Design | State |
|---|---|---|
| 1 | The review product: one actor's project, a pinned source, a review that runs and a report that cites its evidence | delivered |
| 2 | The engine: the catalogue, the tools and the sandbox, evidence adjudication, coverage, the model layer and its specialists | delivered |
| 3 | Evidence beyond the source tree, the engine's proof work, and the SARIF export | delivered: all seven items below are implemented, integrated, covered by the tests their rows name and recorded, which is what done means below; E3's three remaining capabilities are held with their measured reasons, which the catalogue's own bar allows, and the item rows carry each item's evidence |
| 4 | The finding lifecycle and action: comparison, patch preview, an approved GitHub draft PR, the recheck | specified: C1 is partly built and F1 and F2 are not built; the item rows say which |

A phase is done when its items are implemented, integrated, covered by the tests its item names, and recorded. Done is a
statement about behaviour, not a date.

Foundation 0 delivered the initial reference slice: private API and UI, schema and migrations, authentication, ZIP intake,
durable jobs, sandboxed Semgrep, evidence and reports, generated API types and CI. It is item P1 of phase 1 and not a
phase of its own, and the reference slice is not proof of every phase 1 feature.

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
| The PDF | the stored report as a short printed form ([ADR-044](../adr/044-a-report-served-is-the-stored-report-minus-unprovable-blocks.md)) | `infrastructure/render/pdf/`, `backend/tests/test_report_pdf.py` |
| Tool-run detail | the owner can list a review's tool runs and read the raw output a tool kept, inside the raw-diagnostic window ([ADR-052](../adr/052-the-owner-can-read-a-tool-s-raw-output.md)) | `api/routes/diagnostics.py`, `backend/tests/test_be04_owner_paths.py` |
| The operator boundary, application half | no route returns another account's material, and no route exists outside the policy table | `security/authz_matrix.py`, `backend/tests/test_authorization_matrix.py` |

**Done means** a person can register, create a project, add a ZIP or a GitHub revision, run a review, watch it, and read a
report whose every finding points at a file, a line and a digest, with the coverage saying what was not read. It is proven
by the real-backend journeys in `frontend/e2e/` and by the traceability rows for REQ-001 to REQ-010 and REQ-022 to
REQ-028. Every one of those rows is `proved`, and the restore has been run on the machine that runs the stack
(`docs/records/2026-12-26-req-027-restore-drill.md`).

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

Expansion (X1 in the earlier plan) is not a phase item and waits for no phase: new languages, frameworks, providers and
checks arrive one at a time, under the same promotion bar, as the engine's continuous work. What the bar is, and what a
check has to show before it can produce a supported finding, is [detection](04-detection.md)'s; how many checks exist and
how many are supported is the generated page in [security](../security.md), never a number written here.

**Done means** the engine loads one catalogue and nothing else, a check that claims a state has the fixtures and the scan
record that state requires, every run publishes a coverage row per check per target, and a model failure leaves the
deterministic result intact. That bar is checked over the loaded catalogue by `backend/tests/test_catalog_promotion.py` and the pair it leaves
open is closed by `backend/tests/test_support_state_evidence.py`. It is proven by the tests named above and by the generated coverage page in
[security](../security.md).

## Phase 3 — evidence beyond the source tree, and the engine's proof work

Sub-item labels used across the tree, defined here so a reader meets them once: **E1** API evidence, where E1.1 is the URL
asset, E1.2 the OpenAPI contract and the non-archive document upload that delivers it, and E1.3 the sanitized
observation import; **P6** policies and
links, where P6.1 is the internal policy, P6.2 the verified cross-artifact link and P6.3 the access-policy specialist;
**E2** the live specialist run, where E2.2 is the two-agent review recorded on 25 December 2026; **E3** promotion, where
E3.3 is the recorded promotion scan and E3.5 the generator-backed CI inventory; **E4** the Semgrep measurement; **S1**
the SARIF export.

| Item | Design | State |
|---|---|---|
| E1 API evidence | a URL registers an asset and nothing more; an OpenAPI contract with local references only; a sanitized imported observation with its source, capture time and environment | built as API: `api/routes/contracts.py` and `api/routes/observations.py` over `modules/intake/contracts.py` and `observations.py`, registered in `api/app.py`, with `backend/tests/test_contract_route.py`, `test_observation_import.py` and `test_observation_limits_http.py`. An app screen imports one: `ObservationsPanel.tsx` renders from `frontend/src/modules/intake/pages/GitHubIntakePage.tsx`, which the router carries in `frontend/src/app/router/router.eager.tsx`, and `frontend/e2e/real/observations.real.spec.ts` drives the import against the real API |
| The naming split | a run's observation and a customer's imported observation are two records with two names, never one table with a flag | built: migration 0046 creates `imported_observations` and `artifact_links`, and ADR-056 records the decision |
| P6 Policies and links | an internal policy, verified cross-artifact links, an access-policy specialist | built as API: `api/routes/policies.py` and `api/routes/links.py` over `modules/intake/policies.py` and `links.py`, the artifact-link route in the generated authorization matrix, ADR-057, and AGT-004 in `agents/profiles/policy_reviewer/` dispatched by `agents/lead.py` (`docs/records/p63-policy-specialist.md`). An app screen declares both: `PoliciesPanel.tsx` and `ArtifactLinks.tsx` render from the same page and route, and `frontend/e2e/real/policies.real.spec.ts` and `artifact-links.real.spec.ts` drive them against the real API |
| E2 The live specialist run | one recorded review in which the dependency specialist and the conditional reviewer both execute | recorded: `docs/records/live-runs/2026-12-25-e2-2-two-agents.md` reads AGT-001, AGT-002 and AGT-003 executed on one review, with its JSON beside it and `backend/tests/test_e2_2_run_record.py` checking the pair. What remains open is what the record itself says it does not establish: it is one run on one connection, not a repeat, not a second provider and not a deployment |
| E3 Promotion | each `implemented` check earns `supported` with its four fixtures, its limitation and a recorded scan | built: the bar is enforced at load and in the suite, and [the 26 December scan](../records/live-runs/2026-12-26-phase3-promotion-scans.md) promoted twenty-eight capabilities and left three held, each with the measured reason in the record. The `clean` fixture may name the format's shared clean tree instead of a directory of the check's own, which `backend/src/tracex/deterministic/catalog.py` permits |
| E4 The Semgrep measurement | the pre-registered shard measurement finished and its condition applied | recorded: [the measurement](../records/2026-12-26-e4-semgrep-shard-measurement.md) counts the 300 shard jobs the condition named, 304 in the sample, with 0 exit-2 hits against a ceiling of fewer than 8, so `--jobs 1` stays and nothing is reverted; the record also says 121 of 303 finished jobs were cancelled, so a reader counting only jobs that reached a verdict has 182 of the 300 |
| S1 SARIF | an export of the stored report that a repository's code scanning can ingest | built: `GET /v1/projects/{project_id}/scans/{scan_id}/report.sarif` in `api/routes/reports.py`, the renderer in `infrastructure/render/sarif/`, the path in the contract and in the authorization matrix, tested by `backend/tests/test_s1_3_sarif_parity.py` and `test_sarif_route.py`; REQ-029 records it as built and tested |

**Done means** a project can attach a contract and observations and the report separates declared from observed and says
which is stale; every check that claims `supported` has its evidence; E2 and E4 have their records; and a SARIF file
exported from a review matches that review's JSON export.

## Phase 4 — the finding lifecycle and action

| Item | Design | State |
|---|---|---|
| C1 Comparison | two compatible reviews compared, with new, existing and no-longer-observed, and incompatibility made explicit | partly built: the lifecycle and the comparison against the previous round of the same asset exist (`backend/src/tracex/modules/findings/lifecycle.py`, wired in `backend/src/tracex/engine/stages/publish.py` by `lifecycle.load_history`, `lifecycle.state_of` and
`lifecycle.record_missing`), which gives every finding `new`, `persisting`, `reopened`, `not_observed` or `not_comparable`; not built: choosing the pair to compare, a review-level verdict that the two are compatible at all, and the screen |
| F1 Patch preview | a scoped diff against an exact base, applied to a separate copy, with a comparable recheck | not built |
| F2 GitHub fixes | a separate write grant, an approval bound to the repository, branch, base commit and diff, an idempotent retry, and merge distinguished from verified | not built |

**Done means** a customer can see what changed between two reviews and take a fix from proposal to a draft pull
request without TraceX writing anything without a current approval.

## Gaps between the design and the build

The design is the reference and the build is measured against it. This section lists only what the build does not yet do:
each line names the design, what the build delivers instead, and where the gap is recorded. Delivered work is not a
divergence - an item that ships is an item of its phase, listed above as though it had always been planned there.

| The design | What the build delivers | Recorded |
|---|---|---|
| The purge and the maintenance pass run under the statement bound | both run under the 15-second default, and one project's purge has not been measured against it | [gaps](../gaps.md) |
| Weakness ids WK-017 to WK-032 keep the numbers an earlier design chapter gave them | the catalogue's ids stand and are not renumbered, because findings, rules and records already carry them | [gaps](../gaps.md) |

## Stories

The stories the work was organised by, kept so a reference to one still resolves.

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
| TRX-12 | Compare two reviews and track findings | REQ-030 | 4 |
| TRX-13 | Share a report or export it | REQ-014, REQ-029 | 1, 3 |
| TRX-14 | Inspect a diff for a supported finding and approve a copy | REQ-016 | 4 |
| TRX-15 | Approve a specific diff and send it for review | REQ-017 | 4 |
| TRX-16 | Review more frameworks or choose another provider | REQ-021 | 2 |
| TRX-18 | See which checks were applicable and what supports each finding | REQ-006, REQ-009 | 1 |
| TRX-19 | Learn about new advisories for a reviewed dependency inventory | REQ-031 | 2 |
| TRX-20 | Locate a potential exposed secret in an authorized snapshot | REQ-009 | 1 |
| TRX-23 | Watch the queue, and restore the data from a copy | REQ-027 | 1 |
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
