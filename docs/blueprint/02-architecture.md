# TraceX — System architecture

**Status:** technical design baseline; implementation status must be verified in the product repository. **Owner:** System architecture. [Index](README.md).

## Architectural decisions
| ID | Decision | Rationale / rejected alternative |
|---|---|---|
| ADR-001 | Modular monolith with isolated workers | avoid premature service/network complexity |
| ADR-002 | React SPA + Vite, FastAPI same-origin API | independent frontend; no server-side frontend framework |
| ADR-003 | PostgreSQL durable jobs and scoped relational memory | transactional consistency; no mandatory vector database |
| ADR-004 | Private versioned S3-compatible artifacts | large bytes separate from metadata |
| ADR-005 | Deterministic orchestration and policy enforcement | models cannot grant authority |
| ADR-007 | Separate static and dynamic runtimes | preserve offline static boundary |
| ADR-008 | Backend-owned session with email and password sign-in (ADR-015) | no external identity provider; the browser holds only an HttpOnly session cookie |
| ADR-009 | Feature-based modules | one owner for each business invariant |
All are proposed design decisions. Changes require dated rationale, alternatives, impacted requirements, migrations and test evidence in this register (or Git history).

## Stack
| Layer | Selected baseline |
|---|---|
| Web | React, TypeScript, Vite, React Router, Tailwind CSS, shadcn/ui |
| Data fetching | TanStack Query; local state first, Zustand only if justified |
| Forms and visualization | React Hook Form, Zod for form UX, Recharts, Lucide; optional Motion and read-only Monaco |
| API | Python, FastAPI, Pydantic, generated OpenAPI types via openapi-typescript |
| Persistence | PostgreSQL, SQLAlchemy Core, Alembic |
| Identity | Email and password owned by TraceX (argon2id, lockout, SMTP password reset), no external identity provider; server-side sessions |
| Execution | Python worker, PostgreSQL leases, dedicated Linux rootless OCI analyzer |
| Artifacts and secrets | private S3-compatible store, managed secret store |
| Deployment | Docker Compose locally; gateway + separate API/worker/runtime in staging/production |
| Quality | pytest, Vitest, React Testing Library, Playwright, OpenTelemetry, GitHub Actions |
Exact versions, compatibility and licenses are foundation decisions; do not treat candidate technologies as installed.

## Context and boundaries
```mermaid
flowchart TD
 U[Authorized user] --> G[Same-origin gateway]
 G --> W[React static assets]
 G --> A[FastAPI]
 A --> I[SMTP relay for password reset]
 A --> D[(PostgreSQL)]
 A --> S[(Private object storage)]
 J[Durable review worker] --> D
 J --> S
 J --> T[Isolated analyzer runtime]
 J --> M[Model gateway]
 M --> P[Approved model provider]
 A --> H[Scoped GitHub integration]
```
Gateway serves SPA route fallback only for non-API paths. `/v1` and auth paths route to FastAPI; no frontend BFF or direct DB/model access. Production static assets are immutable builds. API validates identity and scope, writes jobs in a transaction, returns promptly. Worker claims leases, executes the plan and publishes saved reports. Analyzer receives only bounded read-only inputs and writes bounded outputs; never receives DB credentials or model keys. Phase 5 dynamic runner is a separate trust zone. GitHub access and advisory refresh are controlled integration processes, not analyzer egress.

## Component ownership
| Component | Responsibility |
|---|---|
| CMP-001 identity/projects/assets | session, ownership, inventory identity |
| CMP-002 ingestion | validate bytes, snapshot and provenance |
| CMP-003 review orchestration | plan, task DAG, budgets, cancellation |
| CMP-004 code intelligence | parsed inventory and bounded context |
| CMP-005 tools/agents/models | adapters, inference, structured observations |
| CMP-006 evidence/correlation | resolvable locators, candidate linkage |
| CMP-007 validation/risk/findings | publication, scoring, stable identities |
| CMP-008 reporting/remediation | saved projections and approved changes |
| CMP-009 security | authorization and enforcement services |
| CMP-010 infrastructure | persistence, jobs, storage, observability |

## Repository structure (target)
```text
tracex/
  README.md
  docs/
    blueprint/                  # these chapters: the design baseline
    adr/                        # numbered, append-only decisions
    records/                    # dated records of live runs and CI failures
    gaps.md  status.md  requirements-traceability.md
    architecture.md  operations.md  quality.md  security.md
    foundation/                 # subsystem pages not yet folded into the four above
  frontend/
    public/
    src/
      app/{router,providers}/
      pages/{landing,auth,dashboard,projects,reviews,findings,settings}/
      features/{projects,inputs,reviews,evidence,coverage,models,remediation,assistant}/
      components/{ui,charts,forms,tables,feedback}/
      layouts/  hooks/  api/  generated/  stores/  lib/  styles/
      main.tsx
    index.html  vite.config.ts  tsconfig.json  package.json  Dockerfile
    e2e/  tests/
  backend/
    src/tracex/
      main.py  api/  core/  contracts/
      modules/
        identity/  projects/  assets/  ingestion/  reviews/
        code_intelligence/  knowledge/  evidence/  findings/  risk/
        reporting/  remediation/
      intelligence/
        orchestration/  planning/  agents/  tools/  models/
        memory/  correlation/  validation/
      infrastructure/
        database/  storage/  jobs/  integrations/  secrets/  observability/
      security/  worker/
    migrations/  tests/  pyproject.toml
  engine/
    weaknesses/                 # one canonical record per weakness
    tools/                      # tool definitions: id, version, licence, capabilities, limits
    advisories/                 # pinned advisory snapshots and the exploit-signal file
    families.json               # which validation family each weakness uses
    languages.json              # the language vocabulary, and whether a model request may contain each one
    ecosystems.json             # the ecosystems, their lockfile names and formats, and the directories to skip
    checks/<check-id>/          # one folder per check: check.json, its rules/ and its fixtures/
  analyzer-runtime/{checks,profiles,runner,tests}/
  contracts/openapi/  configs/  scripts/  loadtest/  .github/workflows/
  compose.yaml  .env.example  .gitignore  Makefile
```
Braces indicate directories, not literal paths. This is a planned layout, not scaffolding. Create modules when first needed. Feature modules own domain types, services, repository ports and policies; shared contracts hold cross-module transport only. Persistence implementations live under infrastructure. API routes delegate to services; workers call the same application interfaces. Domain logic MUST NOT import HTTP, vendor SDKs or worker code. Cross-module calls go through public service/port interfaces; no circular imports or direct manipulation of another module's tables. Composition root wires adapters. Unit tests mirror modules; root tests are cross-component integration and E2E. 

`engine/` is the one folder the detection knowledge lives in: the weakness records, the tool definitions and the pinned advisory data, and one folder per check holding that check's record (`check.json`), its rules and its fixtures. The folder is the manifest: the rule files and any config file beside them that the record lists by digest are the files the folder holds, its fixtures resolve relative to the folder, and the folder name is the check id, so a record and its folder cannot disagree. A config file counts because it changes what a tool reports, so a rule set is read and digested as one set and a file cannot be loaded and left out of the digest, or digested and never loaded. ADR-042 records that decision, and why a shared pack directory for configs was rejected: it hides the case where two checks ship different configs for one tool run. There is one layout. The loader reads `engine/` and nothing else: the folders the move left behind (`capabilities/`, `rules/`, `knowledge/weaknesses/`, `tool-definitions/`) are gone from the tree, nothing is read through a fallback, and a check the engine does not hold is not a check. Which of the modules below exist today, and where the tree differs from this table, is recorded in `docs/foundation/` and the gap ledger; the table is the target, not a claim about the tree.

## Frontend architecture
Route groups: public `/`, `/auth/*`; private `/projects`, `/projects/:id/{overview,assets,inputs,reviews,findings,evidence,coverage,reports,remediation,assistant}`; `/settings`. Feature availability follows implementation and authorization. Route wrappers are UX only; API enforces authorization. TanStack Query owns remote cache keyed by account/project/review; clear on logout or identity switch. Forms use client validation only for feedback; server is authoritative. Poll status with bounded backoff while active and stop at terminal state/unmount. Respect cancellation, network errors and session expiry. Render evidence as text, never executable HTML. Read-only source viewer and redacted copy controls. Model selector on New Review; connection secrets entered in Settings only. Generate TypeScript API types from backend OpenAPI in CI; do not maintain duplicate transport models. Use loading skeletons, empty states, error recovery and accessible labels; no fabricated progress or fake dashboard metrics.

## Execution architecture
```mermaid
flowchart LR
 A[Ingest] --> B[Snapshot and inventory]
 B --> C[Plan]
 C --> D[Deterministic tools]
 C --> E[Eligible context tasks]
 D --> F[Observations]
 F --> G[Specialists]
 E --> G
 G --> H[Evidence and candidates]
 F --> H
 H --> I[Correlation and validation]
 I --> J[Risk and publication]
```
The DAG permits independent tasks in parallel; dependencies are explicit. Durable run states: queued, preparing, running, validating, publishing, completed, partial, failed, cancelled. Only a fenced current lease can change execution state. Cancellation is checked before external calls and publication; terminal runs are immutable. A retry uses a new attempt and records previous failure; bounded retry only for transient errors. A partial report preserves validated results and explicit failed coverage; no usable report means failed. Cache keys include project, snapshot, tool/rule/knowledge/config versions and applicable model/prompt versions; initial cache is deterministic-only. Never reuse authorization decisions. Scale API replicas and worker concurrency separately after load measurements; no service extraction without measured need.

## Design references
[Product requirements](01-product.md), [data contracts](03-data-and-contracts.md), [intelligence](04-intelligence.md), [analysis](05-security-analysis.md), [trust policy](06-platform-security.md), [delivery](08-delivery.md). Official reference targets: https://react.dev/learn/build-a-react-app-from-scratch ; https://vite.dev/guide/ ; https://fastapi.tiangolo.com/ ; https://www.postgresql.org/docs/ . Exact current versions are not verified by this blueprint.

## Detailed module layout and ownership
Paths below are relative to `backend/src/tracex/` unless stated otherwise. They are intended implementation locations, not requirements to create empty files. Each module owns its public service interface, domain invariants and repository port; database implementations remain under infrastructure. Shared transport contracts are defined in the data specification.

| Module | Internal files/directories | Responsibility and boundary |
|---|---|---|
| api | app.py, routes_auth.py, routes_projects.py, routes_uploads.py, routes_scans.py, routes_extra.py, routes_github.py, routes_inventory.py, deps.py, errors.py, idempotency.py | HTTP parsing, session dependency, response projection; no analyzer invocation |
| core | settings.py, errors.py, clock.py, ids.py | validated settings and small dependency-free utilities |
| contracts | review.py, evidence.py, finding.py, execution.py, events.py | shared typed boundary payloads; no persistence logic |
| modules/identity | service.py, sessions.py, repository.py | identity lifecycle and session state; enforcement delegates to security |
| modules/projects | domain.py, service.py, repository.py | project ownership and lifecycle |
| modules/assets | service.py, repository.py, identifiers.py | asset identity, environment and criticality |
| modules/ingestion | service.py, classifier.py, normalizer.py, provenance.py, adapters/{zip,github,openapi,observations,policy,url_asset}.py, validators/{archive,schema,size}.py | normalize source and evidence; no execution of uploaded code |
| modules/reviews | service.py, manifest.py, status.py, repository.py | review intent, immutable manifest, public progress |
| modules/code_intelligence | parsers/, indexing/, symbols/, graphs/, frameworks/express/, retrieval/, service.py | code structure and bounded context; no claims of runtime reachability |
| modules/knowledge | catalog.py, advisory.py, importer.py, versioning.py | approved catalog and advisory snapshots; runtime read-only |
| modules/evidence | service.py, resolver.py, provenance.py, integrity.py, redaction.py, types/ | resolve locators and store attributed evidence |
| modules/findings | service.py, identity.py, lifecycle.py, repository.py | persistent identity, occurrence and disposition |
| modules/risk | service.py, cvss.py, confidence.py, priority.py | deterministic assessment using versioned policy |
| modules/reporting | builder.py, projection.py, exports/{json,pdf,sarif}.py | saved projection only; no re-analysis |
| modules/remediation | proposals.py, verification.py, service.py, repository.py | exact-base proposals, approvals and verification status |
| intelligence/orchestration | workflow.py, state_machine.py, scheduler.py, recovery.py | task DAG, transitions, retries and fenced publication |
| intelligence/planning | planner.py, applicability.py, task_graph.py, capability_registry.py, budget.py | deterministic selection and explicit exclusions |
| intelligence/agents | registry.py, runtime.py, context_builder.py, response_parser.py, communication.py, profiles/, specialists/, reviewers/, assistants/ | bounded inference, typed handoffs, profile ownership |
| intelligence/tools | registry.py, execution.py, failure.py, normalizers/, applicability.py | approved-adapter selection and the registry validation; the adapters themselves run inside the analyzer runtime, which is the boundary that keeps them off the worker's network and credentials |
| intelligence/models | gateway.py, registry.py, capabilities.py, usage.py, retry.py, providers/ | provider I/O and cost accounting |
| intelligence/memory | working.py, checkpoints.py, retrieval.py, project_context.py, cache.py, retention.py | scoped context and recovery; no duplicate finding history |
| intelligence/correlation | fingerprint.py, grouping.py, cross_artifact.py, conflicts.py | candidate grouping; never mutates historical report |
| intelligence/validation | service.py, predicates.py, decisions.py | evidence validations and conditional review |
| infrastructure/database | session.py, repositories/, unit_of_work.py | SQLAlchemy persistence and transaction boundaries |
| infrastructure/storage | objects.py, checksums.py | object version and digest operations |
| infrastructure/jobs | leases.py, queue.py, outbox.py | durable job claims and delivery |
| infrastructure/integrations | github/, advisory_fetch/ | scoped external integration; distinct read/write grants |
| infrastructure/secrets | store.py | managed secret references |
| infrastructure/observability | logging.py, metrics.py, tracing.py | safe telemetry |
| security | authorization.py, scope.py, session_policy.py, tool_policy.py, model_policy.py, approvals.py, audit.py | enforcement before effects; no model-derived authority |
| worker | main.py, handlers.py | entry point for same application interfaces as API |

### Frontend internal layout
`frontend/src/app/` owns router and provider composition; `pages/` owns route composition only; `features/` owns feature-specific components, hooks and query keys. Add `features/{auth,projects,assets,inputs,reviews,findings,evidence,coverage,models,reports,remediation,assistant,integrations,settings}/` as each phase needs them. Shared `components/ui/` contains reusable primitives; charts, forms, tables and feedback are presentation-only. `api/client.ts` owns session-aware fetch, CSRF header, structured errors and request IDs; `generated/` contains generated transport types; `stores/` only transient client UI state; `lib/` contains formatting and utility functions; `styles/` owns theme tokens and responsive rules. Use a single route registry and feature availability source; direct deep links must load or show the correct permission/error state. Never persist API keys or session tokens in browser storage.

### Runtime and definition directories
| Directory | Contents | Ownership |
|---|---|---|
| engine/weaknesses | one canonical record per specific weakness | security analysis |
| engine/tools | registry entries referencing an approved adapter and its version | intelligence |
| engine/advisories | source definitions and pinned snapshots, not private inventories | security analysis |
| engine/families.json | which validation family each weakness uses; the predicates themselves stay in code | security analysis |
| engine/languages.json | the language vocabulary: the extensions each language owns, `model_visible` for the model side and `analysed` for the scanner side; a tree without a readable file does not start, so no built-in list can stand in for it | intelligence |
| engine/checks/<check-id> | one folder per check: `check.json` is its manifest, beside its `rules/` and `fixtures/` | AppSec |
| engine/ecosystems.json | the ecosystems, the lockfile names each writes and the format each is read as, and the directories the reader skips | security analysis |
| configs | limits, licence policy and model profiles | relevant owning specification |
| analyzer-runtime/checks | the internal checks, run inside the sandbox rather than in the worker | platform |
| analyzer-runtime/runner | bounded execution, resource enforcement, output collection | platform |
| analyzer-runtime/profiles | distinct static-offline and authorized live profiles | platform/security |
| contracts/openapi | the committed OpenAPI document that CI verifies against the app | backend |
| compose.yaml | the local stack: web, API, worker, PostgreSQL, object store and the maintenance service | operations |
| scripts | reviewed generation and validation commands, including the checks CI runs | engineering |
| backend/tests, frontend/e2e | cross-module integration, contracts, end-to-end and security regressions | QA |
| .github/workflows | CI engineering checks and the advisory refresh | platform |

### Documentation layout
This folder is the design and changes only when the design changes. `docs/` is the engineering record and moves with the code: `docs/README.md` is its map; `docs/adr/` holds one numbered decision per file; `docs/records/` holds the dated record of what ran, one file per live run or CI failure; `docs/architecture.md`, `docs/operations.md`, `docs/quality.md` and `docs/security.md` hold the backend layout, the operational notes, what the tests prove and the authorization and coverage matrices; `docs/gaps.md` is the gap ledger; `docs/status.md` is the dated snapshot and the roadmap; and `docs/requirements-traceability.md` is the requirement-to-proof map. `docs/foundation/` holds the subsystem pages that are not yet folded into the four pages above. A dated record describes what happened when it was written and is not corrected afterwards.

### Dependency and integration rules
| Caller | Allowed dependency | Prohibited shortcut |
|---|---|---|
| React | HTTP contracts | direct database or provider calls |
| API | module public services, security | direct worker or analyzer execution |
| orchestration | planning, module service ports, approved tool/model ports | arbitrary adapter discovery from uploaded content |
| agent runtime | scoped retrieval and model gateway | direct DB writes, shell, external network or grants |
| findings/reporting | validated evidence and risk interfaces | raw model text as published truth |
| infrastructure | repository/adapter ports and vendor SDKs | changing domain decisions |

### Sequence: source review
```mermaid
sequenceDiagram
 participant U as React
 participant A as FastAPI
 participant S as Artifact store
 participant D as PostgreSQL
 participant W as Worker
 participant T as Analyzer
 U->>A: Upload intent and finalize
 A->>S: Verify object version and digest
 A->>D: Commit review and job
 A-->>U: Accepted review ID
 W->>D: Claim fenced lease
 W->>T: Approved bounded snapshot request
 T-->>W: Observations and coverage
 W->>W: Scoped specialists, evidence, validation, risk
 W->>D: Publish report atomically
 U->>A: Poll status and read report
 A-->>U: Authorized saved projection
```

### Extension procedure
A new tool, language or agent requires an owning module, typed interface, registry entry, security policy review, fixtures, functional integration tests and an explicit capability scope. Additive changes preserve existing contracts; breaking changes require migration and consumer verification. Do not move business policy into adapters for convenience. A parser or external integration failure must not silently change the supported capability inventory.
