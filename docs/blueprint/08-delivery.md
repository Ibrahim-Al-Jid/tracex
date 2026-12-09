# TraceX — Delivery, phases and operations

**Status:** technical design baseline; implementation status must be verified in the product repository. **Owner:** Delivery, phases and operations. [Index](README.md).

## Canonical development roadmap
| Phase | Scope |
|---|---|
| Foundation 0 | architecture, contracts, schema, runtime, tool and security foundations |
| Phase 1 | Hybrid source security: private React UI, ZIP/GitHub read-only, JS/TS Express/npm, inventory, tools, specialists, evidence/risk, JSON, BYOK |
| Phase 2 | API security: URL assets, OpenAPI, supplied observations; and the Phase 1 follow-ons that belong here: the reviewer and dependency-specialist live run, capability promotion, the Semgrep exit-2 measurement, the advisory refresh |
| Phase 3 | Contextual intelligence: internal policies, linked evidence, Ask TraceX |
| Phase 4 | Vulnerability lifecycle: history, dispositions, PDF, notifications, patch preview, approved GitHub PR, recheck |
| Phase 5 | Authorized dynamic security: isolated live runtime and scoped checks |
| Phase 6 | Integrated platform: schedules, advisory refresh, collaboration/RBAC, operational maturity and coverage expansion, including the dedicated analyzer host, the backup and restore drill and the production object store |
Phases extend one integrated platform. No live target requests in Phases 1–4. Baseline security and observability start in Phase 1. Phase status records implementation, integration, functional tests and unresolved defects. Foundation 0 is the initial engineering package, not a separate product.

## Foundation decisions and provisional limits
P1 must verify local runtime isolation, compatible Python/Node/package versions and lockfiles, email and password sign-in and session flow, tool/rule licenses and offline OSV mode, framework scope, executable OpenAPI and migrations, privacy requirements; hosting-specific checks are Phase 6 work items O2-O4, described below. Assign named owners and deadlines at kickoff; none are assumed. Initial configurable limits: ZIP 50 MiB compressed / 250 MiB expanded / 10,000 entries; model-eligible file 2 MiB; OpenAPI/policy 5 MiB; observations 10 MiB / 10,000 records; one active review per account, two analyzer tasks per review, 12 model calls, 24,000 total tokens, 15-minute review wall time, 120-second analyzer timeout. Reject or record exclusions; no silent truncation. Verify limits using resource-boundary tests and revise via ADR.

## Work packages and dependencies
| Task | phase | Depends | Owner role | Deliverable / acceptance evidence |
|---|---|---|---|---|
| P1 | Foundation 0 | none | Architecture/Platform | spikes, exact versions, contracts, schema, license and isolation decisions |
| P2 | Phase 1 | P1 | Web/Backend | React shell, email and password sign-in, private projects, uploads; TEST-001/002/015 |
| P3 | Phase 1 | P2 | AppSec/Backend | ZIP-to-report deterministic pipeline, catalog, tools, code index, risk; TEST-005/006 |
| P4 | Phase 1 | P1 | AI/Backend | model gateway, BYOK, profiles, budget; TEST-003 |
| P5 | Phase 1 | P3/P4 | AI/Backend | controlled specialists, validation, activity and partial recovery; TEST-004/006 |
| G1 | Phase 1 | P3 | Integrations | GitHub read-only parity and revoked access tests |
| Q1 | Phase 1 | P5 | QA/Platform | concurrency, cache, security and frontend regression |
| E1 | Phase 2 | P5/G1/Q1 | API/AppSec | OpenAPI and imported evidence; TEST-007 |
| E2 | Phase 2 | P5 | AI/AppSec | a live run with the conditional reviewer and the dependency specialist: a fixture with a lockfile and a `needs_review` candidate, one run where both execute, the report committed |
| E3 | Phase 2 | P5 | AI/AppSec | capability promotion one at a time: a stated limitation, a positive fixture that yields the weakness in CI, a clean fixture, and test references, with the validation-ceiling page and its test updated per promotion |
| E4 | Phase 2 | P3/Q1 | QA/Platform | the Semgrep exit-2 flake: the pre-registered 300-shard measurement finished and its condition applied, with the logged facts as the diagnosis input if it recurs |
| E5 | Phase 2 | P3 | AppSec/Platform | the advisory refresh: a scheduled refresh that records its snapshot date and model version, and a report that names the snapshot's date |
| P6 | Phase 3 | E1 | AppSec/AI | verified policies, cross-artifact links; TEST-008 |
| T1 | Phase 3 | P6 | AI/Web | read-only Ask TraceX and citations; TEST-008 |
| C1 | Phase 4 | T1 | Backend/Web | history, dispositions, notifications and PDF; TEST-009/015 |
| F1 | Phase 4 | C1 | AppSec/Backend | patch preview, separate copy, comparable recheck; TEST-009 |
| F2 | Phase 4 | F1 | Integrations | separate write approval, idempotent PR and merge verification; TEST-009 |
| D1 | Phase 5 | F2 | Platform/Security | target grant and separate lab runtime; TEST-010/012 |
| D2 | Phase 5 | D1 | AppSec/Backend | bounded authorized live integration and lab fixtures; TEST-010 |
| M1 | Phase 6 | D2 | Platform/Backend | schedules and advisory refresh; TEST-011 |
| TM1 | Phase 6 | C1/D2 | Backend/Security | team roles, invitations, revocation; TEST-011/012 |
| X1 | Phase 6 | P3/E1 | AppSec/AI | integrated language/provider packs; document unsupported candidates |
| O1 | Phase 6 | M1/TM1/X1 | Platform/QA | operational readiness and recovery: queue limits, rollback, cumulative regression; TEST-014 |
| O2 | Phase 6 | P3/Q1 | Platform/Security | the dedicated analyzer host: the rootless OCI backend chosen and recorded, cgroup memory and pid limits observed, the isolation suite and a real Semgrep scan run on that host |
| O3 | Phase 6 | P2/O2 | Platform/Backend | the backup and restore drill: a backup of a real deployment restored into a fresh one, row counts and byte digests compared, the drill recorded |
| O4 | Phase 6 | P3 | Platform/Backend | the production object store: a real S3 bucket with versioning and an IAM policy, the adapter exercised against it, the app constructing it in that deployment |
Every task has planned/in_progress/blocked/reviewed/done state. Done records implemented behavior, integration tests and updated documentation. Parallel work follows technical dependencies.

The table above is the design's mapping. Its executable form is the traceability page: one row per requirement, naming the module or the test file that proves it, with a status of proved, partial or unproven, and `scripts/check_traceability.py` fails when a requirement has no row, a row names a requirement or a file that does not exist, or a row claims a proof it does not have.

## Requirement traceability and preserved stories
| Requirement | Story | Task(s) | Test(s) |
|---|---|---|---|
| REQ-001 | TRX-01 | P2 | TEST-001/015 |
| REQ-002 | TRX-02 | P2 | TEST-001 |
| REQ-003 | TRX-03 | P2/P3 | TEST-002 |
| REQ-004 | TRX-07 | G1 | TEST-002 |
| REQ-005 | TRX-04 | P4 | TEST-003 |
| REQ-006 | TRX-03/18 | P3/P5 | TEST-005 |
| REQ-007 | TRX-05 | P5/Q1 | TEST-004 |
| REQ-008 | TRX-18 | P3/P5 | TEST-006/012 |
| REQ-009 | TRX-06 | P3/P5 | TEST-006 |
| REQ-010 | TRX-06 | P3 | TEST-015 |
| REQ-011 | TRX-09 | E1 | TEST-007 |
| REQ-012 | TRX-10 | P6 | TEST-008 |
| REQ-013 | TRX-11 | T1 | TEST-008 |
| REQ-014 | TRX-12/13 | C1 | TEST-009/015 |
| REQ-015 | TRX-13 | C1 | TEST-009 |
| REQ-016 | TRX-14 | F1 | TEST-009 |
| REQ-017 | TRX-15 | F2 | TEST-009 |
| REQ-018 | TRX-21 | D1/D2 | TEST-010/012 |
| REQ-019 | TRX-19/22 | M1 | TEST-011 |
| REQ-020 | TRX-17 | TM1 | TEST-011 |
| REQ-021 | TRX-16/20 | P3/X1 | TEST-005/013 |
| REQ-022 | TRX-23 | P1/Q1/O1 and every phase | TEST-012/014 |
| REQ-023 | TRX-08 | Q1 and every phase | TEST-004/015 |
| REQ-024 | TRX-24 | P3 | TEST-005 |
| REQ-025 | TRX-25 | P3 | TEST-005 |
| REQ-026 | TRX-26 | P2 | TEST-015 |
| REQ-027 | TRX-23 | O1 | TEST-014 |
NFR-001/007 → TEST-012; NFR-002 → TEST-004; NFR-003 → TEST-013; NFR-005 → TEST-005/006; NFR-004 → TEST-015; NFR-006 → TEST-004/014; NFR-008 → TEST-014. Story IDs TRX-01 through TRX-23 are retained; TRX-24–26 cover added capabilities. Requirements own acceptance behavior; tests own test families; tasks own implementation timing.

## Runtime topology and local development
Reference hosting retains React static frontend and same-origin gateway, FastAPI API, separate Python worker, managed PostgreSQL RDS, private versioned S3 and Secrets Manager; dedicated Linux analyzer host with pinned rootless OCI images. Local Docker Compose starts web/API/worker, PostgreSQL and S3-compatible test store or test adapters; no production keys in local files. P1 determines actual image digests, Python/Node LTS versions and lockfiles. Environment templates contain names only: DATABASE_URL, OBJECT_STORE_BUCKET, TRACEX_SESSION_SECRET and TRACEX_SMTP_* for password reset, secret reference, runtime endpoint, job limits, model configuration. Separate dev/test/staging/prod credentials and buckets. Phase 5 separate authorized runner, not connected to static sandbox network or private services by default.

## Continuous integration and engineering checks
The pipeline is one workflow with one job per subject, and a change is read from the jobs on its own head. A first job, `changes`, decides which areas a change touches, so a backend change does not rebuild the web app and a documentation change runs the documentation checks alone. `ci-required` is the one required check, and it is the only thing a merge waits on: a job that ran and failed blocks the merge, a job that was skipped because the change did not touch its area does not, and a run where every job was skipped fails the gate, because nothing having run is not a pass. The one job whose skip the gate refuses by name is `contract`: it carries no condition, so a skip means the job did not happen rather than that the check was unnecessary.
1. `backend-static`, `backend-tests` and the `backend` job that follows them: lint and typecheck, then the suite split over four shards; `backend` fails unless every shard saw the same suite, the shards together ran exactly what a full collection finds with no file run twice, and no test was skipped for a missing tool.
2. `tool-e2e` and `tool-e2e-cover`: the analyzer end-to-end tests with every pinned binary installed, semgrep, osv-scanner, gitleaks and trivy at the versions the tool definitions name, split in two, then a job that checks the parts add up to the whole selection with no file run twice.
3. `web`, `web-e2e` and `web-e2e-real`: frontend lint, typecheck and unit tests, then the mocked Playwright journeys. `contract` is its own job and checks the generated TypeScript types against the OpenAPI contract, on every change, saying in its output whether the check was needed. `web-e2e-real` runs journeys against a real API, worker, PostgreSQL and the pinned analyzers; the real-model journey additionally needs a provider key and is skipped without one. It runs on every pull request that touches the frontend or the backend, and on every push to main whatever the merge touched, because it is the only job that takes a change from upload to a real report and a merge that broke it was invisible on main until a later pull request happened to touch the frontend.
4. `isolation`, `docker`, `migration-rollback`, `secret-scan`: sandbox escape and resource-limit tests on the selected runtime; the stack built, its images scanned, cold-started three times, brought up, smoked over HTTP through the web container, put through one real scan, and stopped and started again with its data intact; a migration rolled back on the previous schema; history and working tree scanned for credentials. The image scan sits inside the `docker` job, beside the build whose images it scans, rather than on a runner of its own, and it reports rather than gates: it counts the HIGH and CRITICAL findings that have a fix and fails only when its gate is switched on, because the base images carry findings this repository cannot fix itself.
5. `docs-paths`, `change-size`, `traceability`, `coverage-matrix`: the repository checks described in [testing](07-testing.md). Each fails a change rather than warning about it.
6. `advisory-refresh` is not part of a pull request: it runs weekly and by hand, rebuilds both advisory snapshots from the OSV export, verifies each against its manifest, and opens one pull request carrying the changed data and its counts.

Destructive schema changes use expand/migrate/contract and backups. A check that cannot run is a failure: the shards must account for every test a full collection finds, and a test skipped for a missing tool fails the job.

### Hosting sequence
Keep local Compose and CI as the reference during development. Paid hosting decisions, the dedicated analyzer host setup (O2) and deployment-specific isolation verification are Phase 6 work, sequenced after the platform is integrated. Do not claim host verification before it occurs. Retain runtime isolation and authorization in local development.

## Observability and operations
Correlation IDs across web/API/worker; trace stage timings and queue age, provider wait, analyzer time, tokens, actual cost where available, failure reason, cache hits, first usable result, p50/p95. Avoid high-cardinality IDs in metric labels, raw prompts/code/keys in logs. Health endpoints separate liveness/readiness; alert on queue backlog, stale leases, repeated provider failures, storage errors, budget spikes or scope denial anomalies. Proposed initial queue age alert 5 min and stale heartbeat 60s; verify during P1. No silent background retries after cancellation. User notices safe and actionable. 

## Runbooks
| Event | Action | Recovery evidence |
|---|---|---|
| worker crash | expire lease, reclaim with new generation; reject stale writes | same run checkpoint and no duplicate report |
| analyzer timeout | stop isolated task, record failed coverage, preserve valid evidence | partial or failed state accurate |
| provider outage | bounded retry, static fallback, safe error | no key/raw prompt in logs |
| storage checksum failure | quarantine object, reject snapshot | no analysis of changed bytes |
| credential compromise | disable connection, rotate key, revoke affected grants | audit + scope regression |
| unsafe live task | emergency stop, revoke target, isolate runner | no further requests; incident record |
| faulty deployment | disable tool/rule/model version, roll back compatible image | preserved prior reports and manifest |
| data recovery | restore encrypted DB and referenced object versions in isolated environment | ownership and digest integrity, verified recovery behavior |

## Maintenance and operational risks
Daily operational checks when deployed; periodic restore drills and dependency updates. Proposed recovery objectives: RPO 24h/RTO 4h, verify through restore drills. Audit retention and deletion follow platform security. Track actual usage and enforce cost, token and concurrency limits. Never store customer source or secrets in Git. Address unsafe runtimes, broken migrations, incompatible licenses, data leakage and scope creep as engineering defects; disable affected unsafe functionality until corrected.

## Design change control
Maintain the canonical specifications together. Record unresolved technical decisions, affected contracts and implementation status. Exact DDL/OpenAPI, rule packs, versions, licenses and deployment isolation remain implementation deliverables where not already verified. This folder is the design baseline: where the code has settled differently, the difference is recorded in the gap ledger and named at the point in a chapter where it matters, and this folder is not quietly rewritten to match the code.

## Phase 1 user stories

| ID | User story | Acceptance criteria | Delivery stage |
| --- | --- | --- | --- |
| TRX-01 | As a customer, I can sign in and see my projects in a sidebar. | A verified session loads only the account's projects. The sidebar and keyboard navigation work on desktop and in the mobile drawer. Signing out ends report access. | P2 |
| TRX-02 | As a customer, I can create and switch projects. | `New Project` creates an owned project, opens its overview, and adds it to the sidebar. Review history and artifacts stay attached to the selected project. | P2 |
| TRX-03 | As a project owner, I can upload a ZIP and run a hybrid source review. | A supported upload is pinned by digest and internally routed to applicable checks. The customer sees the source and coverage. Invalid archives, oversized uploads, and artifacts from another project are rejected. | P2, P3, P5 |
| TRX-04 | As a customer, I can connect an AI provider. | The selected model is verified before enabling the connection. Settings reveal readiness and rotation controls. Stored key material is excluded from API responses and logs. | P4 |
| TRX-05 | As a customer, I can see what the review is doing and which specialists ran. | The page shows persisted stages, agent names, and distinct queued, running, completed, skipped, failed, and cancelled states where applicable. Reload shows the same state. The status and export contracts expose safe messages and evidence coverage. | P5, Q1 |
| TRX-06 | As a customer, I can understand the result and what to do next. | The evidence card shows the source, locator, revision, severity, confidence, and suggested resolution where supported. An uncertain candidate is labeled `Needs Review`. Authorized JSON uses the same stored report. | P3, P5 |
| TRX-07 | As a project owner, I can review a specific GitHub revision. | The GitHub App exposes authorized repositories for selection. The report identifies the pinned commit. A retry uses the same snapshot and duplicate submissions resolve consistently. | G1 |
| TRX-08 | As a customer, I can inspect actual review execution. | Show persisted tool and agent activity, errors, partial coverage and final report state without fabricated progress. | P5, Q1 |
| TRX-18 | As a customer, I can see which checks were applicable and which evidence supports each finding. | The lead assigns source and dependency evidence to their owning specialists. A missing lockfile skips the dependency task with a reason. Related candidates are merged, distinct root causes stay separate, and failed tasks preserve usable static findings. | P5, Q1 |


## Feature plan and later stories

| phase and feature | Story | Acceptance criteria | Delivery stage |
| --- | --- | --- | --- |
| **Phase 2 · API Evidence Review** | **TRX-09.** As a customer, I can attach an API asset URL, a sanitized observation, or an OpenAPI file to my project. | A URL registers the asset. The report distinguishes declared and observed facts by source and scope. Integrate the contract specialist with deterministic checks and verify typed handoffs. | E1 |
| **Phase 3 · Evidence Linking** | **TRX-10.** As a customer, I can submit role or policy information and connect it to the relevant source or API evidence. | Verified links support combined checks. Conflicting or unrelated records keep separate scopes. Integrate an access-policy specialist for applicable linked evidence. | P6 |
| **Phase 3 · Ask TraceX** | **TRX-11.** As a customer, I can ask about a selected review or finding and get a plain-English answer. | The report panel explains priorities, evidence, coverage, and suggested fixes. It cites authorized records, states when evidence is insufficient, and uses a separate request budget. | T1 |
| **Phase 4 · Review History** | **TRX-12.** As a project owner, I can compare two compatible reviews and track findings. | The comparison labels new, existing, and no-longer-observed findings. Incompatible coverage is visible. The owner can record a finding status and note. | C1 |
| **Phase 4 · Review Notifications and Export** | **TRX-13.** As a customer, I can share a report or receive an optional completion notification. | PDF reflects saved report data: the verdict counts, the findings and the limitations, with per-check detail left to the app. Notification settings are opt-in and the link opens the authorized project report. Optional SARIF covers supported source findings. | C1 |
| **Phase 4 · Patch Preview and Downloads** | **TRX-14.** As a project owner, I can inspect a diff for a supported finding and approve a revised copy. | The approval shows the exact diff, pinned base, and affected files. A ZIP or OpenAPI export is generated from a separate copy. Rechecks show verified and pending conditions. | F1 |
| **Phase 4 · Approved GitHub Fixes** | **TRX-15.** As a repository owner or authorized maintainer, I can approve a specific diff and send it for review. | Approval binds the repository, target branch, expected base commit, and diff. A mismatch or revoked access stops execution. A retry after branch creation reuses the recorded branch and produces a single PR. A customer merge and comparable recheck are separate events. | F2 |
| **Phase 6 · Coverage and Provider Expansion** | **TRX-16.** As a customer, I can review more supported frameworks or choose another model provider. | Candidate additions pass per-stack functional fixtures, evidence checks and resource limits. Publish the supported rules and known gaps. | X1; earlier compatible additions under relevant task |
| **Phase 6 · Team Collaboration** | **TRX-17.** As an account owner, I can choose to share a project with teammates and assign findings. | Define invitations, roles, report access, assignment, and approval authority before introducing shared projects. Personal project ownership remains available. | TM1 |
| **Phase 6 · Dependency Refresh** | **TRX-19.** As a project owner, I can learn about new advisories for a previously reviewed dependency inventory. | A pinned advisory update can refresh dependency results independently. The report identifies the inventory and advisory versions, and separates advisory matches from confirmed impact. | M1 |
| **Phase 1 · Experimental Redacted Secret Findings** | **TRX-20.** As a project owner, I can locate a potential exposed secret in an authorized snapshot. | The candidate tool pass uses test values. Reports expose location and type, and the value stays redacted in evidence views, logs, model requests, and exports. | P3 if license and redaction tests pass; otherwise X1 |


## Additional story acceptance
| Story | Task | Deliverable and acceptance |
|---|---|---|
| TRX-21 | D1/D2 | Authorized live review only after explicit scoped grant and lab isolation acceptance; expiry, denial and stop behavior verified; unified report retains actual coverage |
| TRX-22 | M1 | Opt-in schedules with bounded execution, idempotent triggers, disable and trigger-time permission check; revoked grants block new work |
| TRX-23 | O1/O3 and P1/Q1 | Operational recovery and security evidence; restore tested with versioned artifacts and ownership checks (O3); baseline safety controls apply from Phase 1 |
| TRX-24 | P3 | Source inventory, symbol and route mapping; unknown edges and parser errors visible; no execution of customer code |
| TRX-25 | P3 | Capability registry and pinned knowledge; inapplicable checks excluded with reason; dangling references rejected |
| TRX-26 | P2 | React SPA, generated types, route reload, session expiration and accessible forms; API enforces scope independently |

## Detailed work-package acceptance
| Task | Required implementation artifacts | Acceptance evidence beyond traceability table |
|---|---|---|
| P1 | decision register, version/license manifest, thin spike, physical Phase 1 schema and OpenAPI | positive/clean fixtures, local runtime isolation, generated frontend types, documented numeric limits and resource tests |
| P2 | private React shell, auth/session, owned projects, upload finalize, migrations | foreign account denial, CSRF denial, pinned bytes after upload reuse, route reload |
| P3 | deterministic pipeline, catalog and capabilities, code index, evidence, risk and JSON | applicable and clean fixtures, exclusions, stable identities, offline scanner mode, ignored repository scanner settings |
| P4 | provider adapter, secret references, verification and model selector | invalid/revoked key, malformed response, rate limit and redaction checks |
| P5 | specialist profiles, conditional reviewer, checkpoints and activity | scoped evidence validations, static fallback, bounded calls and partial report |
| G1 | authorized GitHub intake using snapshot interface | pinned commit, access revocation, equivalent ZIP deterministic parity |
| Q1 | observability, cache and bounded parallel execution | serial and parallel result parity, retry and UI activity regression |
| E1 | API evidence intake and contract checks | URL-only no probing, local references, stale/malformed evidence handled |
| P6 | policy input and verified linking | conflicting and unlinked deployment fixtures remain separately attributed |
| T1 | report-scoped assistant | citations resolve, missing evidence abstains, scope and budget enforced |
| C1 | history, disposition, notifications and exports | comparison compatibility, opt-in, saved-projection parity |
| F1 | exact-base patch preview and separate-copy verification | stale approval denied, original unchanged, regression and recheck status |
| F2 | separately authorized draft PR and post-merge verification | revoked/stale target denied, retry does not duplicate PR, merge not treated as verified |
| D1 | authorization and isolated live lab runner | scope/expiry/revocation/stop tests before enabling |
| D2 | bounded live review integration | authorized lab fixtures and common evidence/coverage pipeline |
| M1 | schedules and advisory refresh | trigger-time authorization, versioned advisory result and idempotency |
| TM1 | team membership and assignment | role matrix, revoked sessions/jobs and isolation verified |
| X1 | compatible expansion candidates | license, compatibility, family coverage and resource limits; record unsupported candidates |
| O1 | operational maturity and cumulative regression | rollback, queue limits, security and integration checks |
| O2 | dedicated analyzer host | rootless OCI backend recorded, cgroup limits observed, isolation suite and a real Semgrep scan on that host |
| O3 | backup and restore drill | a backup restored into a fresh deployment, row counts and byte digests compared, the drill recorded |
| O4 | production object store | a real S3 bucket with versioning and an IAM policy, the adapter exercised against it, the app constructing it |

### Execution and change control
Each package records owner, requirement/story references, dependencies, changed modules, contract versions, functional test references and status. Update the canonical documents and affected contracts together. Preserve package IDs P1–P6 as work-package identifiers, distinct from Phases 1–6. Phase completion is a statement of implemented and integrated scope, not a separate approval process. No completion status is inferred from design text alone.
