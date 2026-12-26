# TraceX — Architecture

**Design baseline.** Owns the runtime shape, the layers, the seam between the deterministic engine and the agent layer,
the module map and the frontend. [Index](README.md).

## Shape

TraceX is a modular monolith with a separate worker. One React single-page app is served same-origin behind nginx; one
FastAPI process answers the API; one worker claims review jobs; one maintenance process runs the purge and the retention
passes; PostgreSQL holds every durable fact; a private object store holds the bytes; a secret store holds key material.
A review never runs in the API process, and the analyzer never runs in the worker's network.

```text
browser -> nginx -> { static web, FastAPI }        FastAPI -> PostgreSQL, object store, secret store
                          |
                          +-> jobs (PostgreSQL)
worker -> claims a job -> engine -> analyzer sandbox (no network) -> observations
   |-> agents (model layer) -> model provider, only with the account's own key and consent
```

Decisions: modular monolith ([ADR-001](../adr/001-modular-monolith.md)), React and FastAPI same-origin
([ADR-002](../adr/002-react-spa--vite.md)), PostgreSQL jobs ([ADR-003](../adr/003-postgresql-durable-jobs-and-scoped-relat.md)),
private versioned object storage ([ADR-004](../adr/004-private-versioned-s3-compatible-artifact.md)), deterministic
orchestration ([ADR-005](../adr/005-deterministic-orchestration-and-policy-e.md)), feature modules
([ADR-009](../adr/009-feature-based-modules.md)).

## The layers

The backend is nine layers, and the edges between them are a rule, not a convention. The rule table and the test that
walks the import graph are the enforcement: `backend/src/tracex/` is read as an AST and a forbidden edge fails the
suite (`backend/tests/test_backend_boundaries.py`).

| Layer | Owns | May import |
|---|---|---|
| `core` | settings, errors, ids, limits, the model request and response types, pagination | nothing of ours |
| `seam.py` | the one interface the engine uses to ask for model work | core |
| `security` | authorization, the policy table, audit, session policy | core |
| `infrastructure` | database, jobs, storage, secrets, rendering, observability | core, security |
| `deterministic` | the catalogue loader, planning, dispatch, normalisers, adjudication, risk, taxonomy | core, infrastructure |
| `modules` | one feature each: identity, projects, assets, ingestion, inventory, code intelligence, reviews, findings, risk, model connections, GitHub intake, maintenance | core, infrastructure, deterministic |
| `agents` | the model gateway, the profiles, the lead, the runtime, the budget | core, infrastructure |
| `engine` | the review itself: stages, run, checkpoints, recovery, state | core, infrastructure, deterministic, modules, agents (through the seam) |
| `api`, `bootstrap`, `worker` | the edge: HTTP, composition, the worker loop | everything |

The engine reaching into the agent layer is reported rather than allowed: the boundary test pins those pairs by count
so the seam's job stays measurable. The rule that matters most is the other direction - the agent side writes exactly
two tables, `review_budgets` and `model_requests`, and the engine writes every other row. A model cannot write a
finding.

## The seam

Deterministic code owns authorization, planning, resource accounting, tool invocation, evidence resolution, publication
and risk. The model layer supplies bounded contextual hypotheses and explanations, and nothing else. The engine asks the
seam for model work; the seam builds a dispatch from the run's pinned model connection, the account's code-sharing
choice read at dispatch time, the profile, the budget and the redacted context. A failure returns a marked static
fallback rather than an exception that loses the deterministic result ([ADR-037](../adr/037-model-connection-selection-and-the-review-seam.md)).

## Modules

| Module | Owns |
|---|---|
| `identity` | accounts, passwords, sessions, lockout, password reset |
| `projects` | ownership, lifecycle, restore window, purge |
| `assets` | the asset identity inside a project, and its declared exposure and criticality |
| `ingestion` | archive validation and extraction, the normalized snapshot, provenance |
| `inventory` | files, packages and routes read from a snapshot, with what could not be parsed |
| `code_intelligence` | the in-memory index: symbols, imports and the route and middleware relationships the route checks read |
| `reviews` | review intent, the manifest, stage rows, status, coverage, the report body |
| `findings` | finding identity, occurrences, evidence links, dispositions, the cross-review lifecycle |
| `risk` | the assessment, the priority policy, the owner's override |
| `model_connections` | the account's provider connections, verification, rotation, the model list |
| `intake` | an OpenAPI contract, a policy document, a verified link between two artifact versions, and a sanitized imported observation: what each is, what is refused, and how it is stored |
| `github_intake` | the installation, the repository and ref picker, the pinned fetch |
| `maintenance` | the purge, the expiry of abandoned uploads and raw diagnostics, the audit partition drop |
| `dependencies` | lockfile reading for the ecosystems the vocabulary names |

A module owns its invariants and its repository port. Routes parse, authorize and project; they do not decide. The
service a route calls is the same one the worker calls, which is what keeps an API answer and a worker answer the same
answer.

## Execution

A review is a run with a manifest frozen before any analysis. The worker claims a job with a fenced lease, moves the run
through its stages, and publishes once, in one transaction, under the current lease generation. A stale worker cannot
publish; a retry is a new attempt that records the previous failure; a checkpoint is an immutable attempt record, and a
resumed attempt never re-runs committed tools ([ADR-032](../adr/032-persisted-activity-and-partial-recovery.md)).

The stages are the vocabulary the customer sees, and `modules/reviews/stages.py` is the only place they are named: prepare
source, static analysis, specialist analysis, validating findings, publish report. Only the current lease changes a run's state, and cancellation is
checked before any external call and before publication.

Limits are configuration, not constants: the wall clock, the analyzer tasks per review, the token and call budgets, the
statement timeout and the idle-transaction bound all come from `configs/limits.json` and are read where they apply
([ADR-016](../adr/016-numeric-limits.md), [ADR-035](../adr/035-statement-and-idle-transaction-bounds.md)).

## Frontend

The web app is React, TypeScript, Vite, React Router, Tailwind and TanStack Query, on a token layer in
`frontend/src/design-system/index.css` with primitives in `frontend/src/shared/ui`. Routes are composed in
`frontend/src/app/router/routes.tsx`; feature code lives under `frontend/src/modules/`. The API client owns the session,
the CSRF header and structured errors. The transport types are generated from the committed OpenAPI document
([ADR-013](../adr/013-openapi-contract-and-generated-types.md)); the contract check fails when the two disagree, so a
hand-written type cannot stand in for a contract.

The app renders evidence as text and never as executable HTML. It polls the status endpoint with bounded backoff while a
review is active and stops at a terminal state. It never fabricates progress, and it never shows a finding that the
report does not contain.

## Extension

A new check, tool, language or ecosystem is a record in the catalogue, not a code change in three places: a check folder
with its rules and four fixture kinds, a tool definition, and the vocabulary entry it needs. A new provider is an adapter
behind the gateway. A new module is a feature module with its own invariants and port. Additive changes keep the existing
contracts; a breaking change needs a migration and the consumers updated in the same change.

## Where things are

| Path | What it is |
|---|---|
| `backend/src/tracex/` | the API, the worker, the engine, the modules and the layers above |
| `sandbox/` | the runner and the check adapters that execute inside the sandbox |
| `catalog/` | the detection knowledge: checks, tools, weaknesses, advisories, taxonomies, vocabularies |
| `frontend/` | the React single-page app |
| `contracts/openapi/` | the committed OpenAPI document the web types are generated from |
| `configs/` | limits, licence policy, model profiles |
| `scripts/`, `loadtest/` | repository checks and operational utilities; load tests |
| `docs/` | the engineering record, mapped in [docs/README](../README.md) |
