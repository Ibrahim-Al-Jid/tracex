# TraceX v3.1 — Delivery, releases and operations

**Status:** proposed design baseline; all product capabilities are planned unless supported by future release evidence. **Owner:** Delivery, releases and operations. [Index](README.md).

## Canonical release roadmap
| Release | Version | Scope | Exit gate |
|---|---|---|---|
| R1 | v0.1 | Hybrid Security MVP: private React UI, ZIP/GitHub read-only, JS/TS Express/npm, code inventory, tools, specialists, evidence/risk, JSON, BYOK | end-to-end source pilot of two arms: HM on 10 declared holdout cases and R on all 24, 1 repeat, point estimate only; isolation and parity (changed 5 Dec 2026, see "Gate change: the R1 pilot") |
| R2 | v0.2 | API Security: URL assets, OpenAPI, supplied observations | declaration/observation separation and provenance |
| R3 | v0.3 | Contextual Intelligence: internal policies, linked evidence, Ask TraceX | link/citation/abstention and cross-artifact cohort |
| R4 | v0.4 | Vulnerability Lifecycle: history, dispositions, PDF, notifications, patch preview, approved GitHub PR, recheck | exact-base/diff, retry, export and comparison regression |
| R5 | v0.5 | Authorized Dynamic Security: separate lab-first live runtime and scoped DAST | authorization, stop, isolation and labeled lab cohort |
| R6 | v1.0 | Integrated Security Platform: schedules, advisory refresh, collaboration/RBAC, operational maturity and gated expansion | cumulative regression, reauthorization and recovery drill |
Foundation P1 is not a release. Releases are cumulative; no live target requests in R1–R4. R1 is graduation minimum; R2–R3 extensions depend on gates and team capacity. R4–R6 are target milestones. Optional experimental tools/languages/providers are enabled only on measured value, license and coverage approval; they may be deferred with explicit reason. Baseline security and observability start in R1, not R6. Patch releases fix defects without changing scope.

## Foundation decisions and provisional limits
P1 must verify runtime isolation on actual host, compatible Python/Node/package versions and lockfiles, OIDC/session flow, tool/rule licenses and offline OSV mode, framework scope, executable OpenAPI and migrations, dataset feasibility, hosting cost and privacy requirements. Assign named owners and deadlines at kickoff; none are assumed. Initial unmeasured limits: ZIP 50 MiB compressed / 250 MiB expanded / 10,000 entries; model-eligible file 2 MiB; OpenAPI/policy 5 MiB; observations 10 MiB / 10,000 records; one active review per account, two analyzer tasks per review, 12 model calls, 24,000 total tokens, 15-minute review wall time, 120-second analyzer timeout. Reject or record exclusions; no silent truncation. Verify and revise via ADR before pilot. Release thresholds and cohort sizes are governed by evaluation.

## Work packages and dependencies
| Task | Release | Depends | Owner role | Deliverable / acceptance evidence |
|---|---|---|---|---|
| P1 | R1 | none | Architecture/Platform | spikes, exact versions, contracts, schema, license and isolation decisions |
| P2 | R1 | P1 | Web/Backend | React shell, OIDC, private projects, uploads; TEST-001/002/015 |
| P3 | R1 | P2 | AppSec/Backend | ZIP-to-report deterministic pipeline, catalog, tools, code index, risk; TEST-005/006 |
| P4 | R1 | P1 | AI/Backend | model gateway, BYOK, profiles, budget; TEST-003 |
| B1 | R1 | P1 | Evaluation | frozen development/holdout and scorer |
| B2 | R1 | P3/B1 | Evaluation | rules-only baseline and thresholds before tuning |
| P5 | R1 | P3/P4/B2 | AI/Backend | controlled specialists, validation, activity and partial recovery; TEST-004/006 |
| G1 | R1 | P3 | Integrations | GitHub read-only parity and revoked access tests |
| Q1 | R1 | P5 | QA/Platform | concurrency, cache, security and frontend regression |
| B3 | R1 | Q1/G1/B2 | Evaluation | HM vs R pilot on the existing holdout; TEST-013 (seven-arm pilot and ablations moved to a later stage) |
| E1 | R2 | B3 | API/AppSec | OpenAPI and imported evidence; TEST-007 |
| P6 | R3 | E1 | AppSec/AI | verified policies, cross-artifact links; TEST-008 |
| T1 | R3 | P6 | AI/Web | read-only Ask TraceX and citations; TEST-008 |
| C1 | R4 | T1 | Backend/Web | history, dispositions, notifications and PDF; TEST-009/015 |
| F1 | R4 | C1 | AppSec/Backend | patch preview, separate copy, comparable recheck; TEST-009 |
| F2 | R4 | F1 | Integrations | separate write approval, idempotent PR and merge verification; TEST-009 |
| D1 | R5 | F2 | Platform/Security | target grant and separate lab runtime; TEST-010/012 |
| D2 | R5 | D1 | AppSec/Backend | bounded authorized live integration and lab cohort; TEST-010 |
| M1 | R6 | D2 | Platform/Backend | schedules and advisory refresh; TEST-011 |
| TM1 | R6 | C1/D2 | Backend/Security | team roles, invitations, revocation; TEST-011/012 |
| X1 | R6 | B3/E1 | AppSec/AI | evaluated language/provider packs; defer failed candidates |
| O1 | R6 | M1/TM1/X1 | Platform/QA | operational readiness and recovery; TEST-014 |
Every task has planned/in_progress/blocked/reviewed/done state; done requires reviewed change, passing tests, updated documentation and gate evidence. All start planned. Parallel work follows dependency graph; no release before previous cumulative gates pass.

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
| REQ-022 | TRX-08/23 | P1/Q1/O1 and every release | TEST-012/014 |
| REQ-023 | TRX-08 | B1/B2/B3 and every release | TEST-013 |
| REQ-024 | TRX-24 | P3 | TEST-005 |
| REQ-025 | TRX-25 | P3 | TEST-005 |
| REQ-026 | TRX-26 | P2 | TEST-015 |
| REQ-027 | TRX-23 | O1 | TEST-014 |
NFR-001/007 → TEST-012; NFR-002 → TEST-004; NFR-003/005 → TEST-013; NFR-004 → TEST-015; NFR-006 → TEST-004/014; NFR-008 → TEST-014. Story IDs TRX-01 through TRX-23 are retained; TRX-24–26 cover added capabilities. Requirements own acceptance behavior; tests own test families; tasks own implementation timing.

## Operations
## Runtime topology and local development
Reference hosting retains React static frontend and same-origin gateway, FastAPI API, separate Python worker, managed PostgreSQL RDS, private versioned S3 and Secrets Manager; dedicated Linux analyzer host with pinned rootless OCI images. Local Docker Compose starts web/API/worker, PostgreSQL and S3-compatible test store or test adapters; no production keys in local files. P1 determines actual image digests, Python/Node LTS versions and lockfiles. Environment templates contain names only: DATABASE_URL, OBJECT_STORE_BUCKET, OIDC_ISSUER/AUDIENCE, secret reference, runtime endpoint, job limits, model configuration. Separate dev/test/staging/prod credentials and buckets. R5 separate authorized runner, not connected to static sandbox network or private services by default.

## CI/CD gates
1. lint/typecheck, Python and TypeScript unit tests, generated OpenAPI drift check.
2. migration test on clean and previous schema, integration with DB/storage and fake provider, rule positive/negative fixtures.
3. worker recovery, concurrency, idempotency, authorization and redaction tests; analyzer isolation on selected host.
4. Playwright E2E of TraceX UI (not target navigation in R1–R4), accessibility and mobile checks.
5. dependency/image license and integrity review; publish immutable artifacts to staging; smoke, backup and rollback check; external evaluation release gate.
6. explicit approved promotion; monitor errors and roll back on gate violation. Migration rollback strategy reviewed; destructive schema changes use expand/migrate/contract and backups. 

### Sequence change: hosting last
Decided 4 Dec 2026 with the project owner. Everything that needs the real host (ADR-018, a cost decision) moves to the last step of the delivery sequence, after the work that does not need it. It is recorded here as a change to the order, not as done:
- the hosting choice itself (real host, staging, managed PostgreSQL and S3), and publishing immutable artifacts to staging (the staging part of gate 5);
- the dedicated analyzer host and verifying runtime isolation on it (the isolation part of gate 3; gVisor or Firecracker if the rootless-OCI result is not enough);
- the hosted-analyzer pilot, and the "verify on actual host" items in the P1 foundation paragraph above (runtime isolation, hosting cost and privacy).
Until then the local Compose stack and CI are the reference, the smoke test and backup restore run against them, and anything that needs the host is stated as not verified. Nothing paid is started.

### Gate change: the R1 pilot
Decided 5 Dec 2026 by the project owner. The R1 exit gate no longer asks for the seven-arm pilot. It asks for two arms, HM (hybrid) and R (rules only), reported as a point estimate with no spread and no superiority claim. HM runs on 10 of the 24 holdout cases, not all 24; R (rules only, no model request) runs on all 24; 1 repeat; point estimate only. The 10 are fixed by `evaluation/tools/hm_subset.py` (rule v1, hash order inside each label group, quotas WK-001 2, WK-015 2, WK-016 1, no label 5), written and committed before any holdout case ran, and listed in `evaluation/reports/hm-subset-v1.json`: 5 positive and 5 negative cases. Only 2 positives are on weaknesses still blind (WK-001); 3 are WK-015 or WK-016, spent. Five positive cases say very little about recall: any recall figure from this run is weak, a case count is not a rate, and the report must say "10 cases, not 24". (Cut from 24 to 10 HM cases by the project owner on 5 Dec 2026 to stay inside the free quota.) The seven-arm design, its harness and the ablations move to a later stage that has its own gate. Nothing in the design or the approved thresholds is lowered; the scope of what R1 must show is smaller.

Status at R1 close, 5 Dec 2026: the pilot was deferred by the project owner. R ran on the 24 holdout cases without a score; HM was attempted on 3 of its 10 cases and none was measured. No benchmark exists and the gate was not evaluated. It may be tried later (`docs/releases/r1-release-manifest.md` section 0).

Why:
- Five of the seven arms have no harness.
- The holdout has 10 positives against about 18 needed for the seven-arm comparison.
- A new reserve would take about 900 repositories and about 6,900 lines read on free quota, which is months.

Cost of what will run (the first plan, HM and R on all 24; the 10-case HM arm needs about 50 requests and R needs none): 120 requests. At 100 requests a day across two separate 50-a-day free keys that is about 1.2 days typical, and about 2.9 days at the 12-call ceiling. No paid model and no credits.

القرار: معتمد — إبراهيم حمدي، 5 ديسمبر 2026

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
| bad release | disable tool/rule/model version, roll back compatible image | preserved prior reports and manifest |
| data recovery | restore encrypted DB and referenced object versions in isolated environment | ownership and digest integrity, measured RPO/RTO |

## Maintenance
Daily operational checks for active deployment; periodic restore drills and dependency updates. Proposed pilot RPO 24h/RTO 4h, validate not promise. Audit retention and deletion per security policy. Costs tracked per run, account, tool and model; cap concurrency and token budgets; no unexpected paid calls. Use staging synthetic fixtures only. Record every experiment, decision and release gate in version control and sibling evaluation project. Never store customer source or secrets in Git.
## Release gate and risk register
Release manifest records version, commit, supported capability digest, tool/model/rule/knowledge/policy versions, migration, CI, benchmark report, known limitations, security checklist, rollback plan, reviewer/date. Product, Platform, AppSec and Evaluation approve. Block release for unresolved critical security issue, failed scope isolation, unapproved license, broken migration or missing mandatory evidence. If model quality is inadequate, record results and revise design or defer candidate, rather than fabricate improvement. Risks: scope creep → enforce release boundary; licensing → approved alternative; unsafe runner → block runtime; cost → budgets and fallback; weak dataset → freeze suitable cohort; duplicated docs → owner and link checks; data leak → revoke and incident process. Every release must pass cumulative applicable tests and documented gate. No estimated dates without team capacity.

## Blueprint review and open items
This v3 consolidates v2 into eight specifications, removes conversation fragments, adopts React/Vite, moves GitHub remediation to R4 and live analysis to R5, adds code intelligence, capability registry and HS baseline. These are proposed changes. Exact DDL/OpenAPI, implementation rule packs, real dataset labels, licenses, deployed isolation, benchmark values and measured cost remain foundation or release work; no execution or research superiority is claimed. Keep unresolved decisions visible and update canonical document plus impacted references in one reviewed change. Use Git history rather than copying obsolete blueprints into active docs.

## R1 user stories

| ID | User story | Acceptance criteria | Delivery stage |
| --- | --- | --- | --- |
| TRX-01 | As a customer, I can sign in and see my projects in a sidebar. | A verified session loads only the account's projects. The sidebar and keyboard navigation work on desktop and in the mobile drawer. Signing out ends report access. | P2 |
| TRX-02 | As a customer, I can create and switch projects. | `New Project` creates an owned project, opens its overview, and adds it to the sidebar. Review history and artifacts stay attached to the selected project. | P2 |
| TRX-03 | As a project owner, I can upload a ZIP and run a hybrid source review. | A supported upload is pinned by digest and internally routed to applicable checks. The customer sees the source and coverage. Invalid archives, oversized uploads, and artifacts from another project are rejected. | P2, P3, P5 |
| TRX-04 | As a customer, I can connect an AI provider. | The selected model is verified before enabling the connection. Settings reveal readiness and rotation controls. Stored key material is excluded from API responses and logs. | P4 |
| TRX-05 | As a customer, I can see what the review is doing and which specialists ran. | The page shows persisted stages, agent names, and distinct queued, running, completed, skipped, failed, and cancelled states where applicable. Reload shows the same state. The status and export contracts expose safe messages and evidence coverage. | P5, Q1 |
| TRX-06 | As a customer, I can understand the result and what to do next. | The evidence card shows the source, locator, revision, severity, confidence, and suggested resolution where supported. An uncertain candidate is labeled `Needs Review`. Authorized JSON uses the same stored report. | P3, P5 |
| TRX-07 | As a project owner, I can review a specific GitHub revision. | The GitHub App exposes authorized repositories for selection. The report identifies the pinned commit. A retry uses the same snapshot and duplicate submissions resolve consistently. | G1 |
| TRX-08 | As a pilot reviewer, I can see whether the hybrid is reliable and efficient. | Record evidence quality, precision and recall, token usage, time to first result, full-review p95, and failure cases on a frozen cohort. Compare general and specialist analysis with matched budgets. Run the experiments outside the app. | B1, B2, Q1, B3 |
| TRX-18 | As a customer, I can see which checks were applicable and which evidence supports each finding. | The lead assigns source and dependency evidence to their owning specialists. A missing lockfile skips the dependency task with a reason. Related candidates are merged, distinct root causes stay separate, and failed tasks preserve usable static findings. | P5, Q1 |


## Feature plan and later stories

| Release and feature | Story | Acceptance criteria | Delivery stage |
| --- | --- | --- | --- |
| **R2 · API Evidence Review** | **TRX-09.** As a customer, I can attach an API asset URL, a sanitized observation, or an OpenAPI file to my project. | A URL registers the asset. The report distinguishes declared and observed facts by source and scope. Evaluate a contract specialist against deterministic checks before enabling it. | E1 |
| **R3 · Evidence Linking** | **TRX-10.** As a customer, I can submit role or policy information and connect it to the relevant source or API evidence. | Verified links support combined checks. Conflicting or unrelated records keep separate scopes. Evaluate an access-policy specialist when the evaluation shows a gap. | P6 |
| **R3 · Ask TraceX** | **TRX-11.** As a customer, I can ask about a selected review or finding and get a plain-English answer. | The report panel explains priorities, evidence, coverage, and suggested fixes. It cites authorized records, states when evidence is insufficient, and uses a separate request budget. | T1 |
| **R4 · Review History** | **TRX-12.** As a project owner, I can compare two compatible reviews and track findings. | The comparison labels new, existing, and no-longer-observed findings. Incompatible coverage is visible. The owner can record a finding status and note. | C1 |
| **R4 · Review Notifications and Export** | **TRX-13.** As a customer, I can share a report or receive an optional completion notification. | PDF reflects saved report data. Notification settings are opt-in and the link opens the authorized project report. Optional SARIF covers supported source findings. | C1 |
| **R4 · Patch Preview and Downloads** | **TRX-14.** As a project owner, I can inspect a diff for a supported finding and approve a revised copy. | The approval shows the exact diff, pinned base, and affected files. A ZIP or OpenAPI export is generated from a separate copy. Rechecks show verified and pending conditions. | F1 |
| **R4 · Approved GitHub Fixes** | **TRX-15.** As a repository owner or authorized maintainer, I can approve a specific diff and send it for review. | Approval binds the repository, target branch, expected base commit, and diff. A mismatch or revoked access stops execution. A retry after branch creation reuses the recorded branch and produces a single PR. A customer merge and comparable recheck are separate events. | F2 |
| **R6 · Coverage and Provider Expansion** | **TRX-16.** As a customer, I can review more supported frameworks or choose another model provider. | Candidate additions pass per-stack evidence and quality checks and measured runtime and cost limits. Publish the supported rules and known gaps. | X1; earlier gated additions under relevant task |
| **R6 · Team Collaboration** | **TRX-17.** As an account owner, I can choose to share a project with teammates and assign findings. | Define invitations, roles, report access, assignment, and approval authority before introducing shared projects. Personal project ownership remains available. | TM1 |
| **R6 · Dependency Refresh** | **TRX-19.** As a project owner, I can learn about new advisories for a previously reviewed dependency inventory. | A pinned advisory update can refresh dependency results independently. The report identifies the inventory and advisory versions, and separates advisory matches from confirmed impact. | M1 |
| **R1 · Experimental Redacted Secret Findings** | **TRX-20.** As a project owner, I can locate a potential exposed secret in an authorized snapshot. | The candidate tool pass uses test values. Reports expose location and type, and the value stays redacted in evidence views, logs, model requests, and exports. | P3 if license/redaction/quality gate passes; otherwise X1 |


## Additional story acceptance
| Story | Task | Deliverable and acceptance |
|---|---|---|
| TRX-21 | D1/D2 | Authorized live review only after explicit scoped grant and lab isolation acceptance; expiry, denial and stop behavior verified; unified report retains actual coverage |
| TRX-22 | M1 | Opt-in schedules with bounded execution, idempotent triggers, disable and trigger-time permission check; revoked grants block new work |
| TRX-23 | O1 and P1/Q1 | Operational recovery and security evidence; restore tested with versioned artifacts and ownership checks; baseline safety gates apply from R1 |
| TRX-24 | P3 | Source inventory, symbol and route mapping; unknown edges and parser errors visible; no execution of customer code |
| TRX-25 | P3 | Capability registry and pinned knowledge; inapplicable checks excluded with reason; dangling references rejected |
| TRX-26 | P2 | React SPA, generated types, route reload, session expiration and accessible forms; API enforces scope independently |

## Detailed work-package acceptance
| Task | Required implementation artifacts | Acceptance evidence beyond traceability table |
|---|---|---|
| P1 | decision register, version/license manifest, thin spike, physical R1 schema and OpenAPI | positive/clean fixtures, host isolation, generated frontend types, approved numeric limits and dataset feasibility |
| P2 | private React shell, auth/session, owned projects, upload finalize, migrations | foreign account denial, CSRF denial, pinned bytes after upload reuse, route reload |
| P3 | deterministic pipeline, catalog and capabilities, code index, evidence, risk and JSON | applicable and clean fixtures, exclusions, stable identities, offline scanner mode, ignored repository scanner settings |
| P4 | provider adapter, secret references, verification and model selector | invalid/revoked key, malformed response, rate limit and redaction checks |
| B1 | independent corpus manifests, scorer and adjudication protocol | known fixture scores, frozen holdout and licenses recorded |
| B2 | rules-only development baseline | thresholds approved before hybrid tuning; raw measurements archived |
| P5 | specialist profiles, conditional reviewer, checkpoints and activity | scoped evidence gates, static fallback, bounded calls and partial report |
| G1 | authorized GitHub intake using snapshot interface | pinned commit, access revocation, equivalent ZIP deterministic parity |
| Q1 | observability, cache and bounded parallel execution | serial uncached baseline first, parity, retry and UI activity regression |
| B3 | HM on 10 declared holdout cases vs R on all 24 (seven-arm pilot and ablations moved to a later stage) | failure-inclusive scoring, point estimate only, no spread and no superiority claim |
| E1 | API evidence intake and contract checks | URL-only no probing, local references, stale/malformed evidence handled |
| P6 | policy input and verified linking | conflicting and unlinked deployment fixtures remain separately attributed |
| T1 | report-scoped assistant | citations resolve, missing evidence abstains, scope and budget enforced |
| C1 | history, disposition, notifications and exports | comparison compatibility, opt-in, saved-projection parity |
| F1 | exact-base patch preview and separate-copy verification | stale approval denied, original unchanged, regression and recheck status |
| F2 | separately authorized draft PR and post-merge verification | revoked/stale target denied, retry does not duplicate PR, merge not treated as verified |
| D1 | authorization and isolated live lab runner | scope/expiry/revocation/stop tests before enabling |
| D2 | bounded live review integration | labeled lab cohort and common evidence/coverage pipeline |
| M1 | schedules and advisory refresh | trigger-time authorization, versioned advisory result and idempotency |
| TM1 | team membership and assignment | role matrix, revoked sessions/jobs and isolation verified |
| X1 | measured expansion candidates | license, compatibility, family coverage and cost gate; record deferred candidates |
| O1 | operational maturity and cumulative regression | backup/restore, rollback, queue limits, security and release sign-off |

### Execution and change control
Each package is a vertical slice with an assigned owner, requirement/story references from the traceability matrix, dependent packages, changed modules, contract versions, acceptance evidence and status. A package starts only after prerequisites and current contracts are approved. Use Git history for approved changes to these nine documents; do not maintain a competing plan. A release sign-off records source commit, artifact versions, migration revision, capability manifest, known limitations, test run IDs, evaluation report references, approved deviations and responsible reviewer. No gate may be marked passed solely from this blueprint. The release schedule and cost depend on measured team capacity and spikes; no dates or completed work are fabricated.
