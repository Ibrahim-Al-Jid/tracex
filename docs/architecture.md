# Architecture

How the system is built, as the tree holds it: the backend's packages and the rule between them, the modules and what
each owns, the review as the engine runs it, the agent layer that reads what the deterministic pipeline finds, and the
frontend. The design is [blueprint/02-architecture.md](blueprint/02-architecture.md) and owns the module map as designed;
this page owns the map as built and links the design where the two are the same thing. What is still missing is
[gaps.md](gaps.md), and why something is the way it is is an [ADR](adr/README.md).

The proposal this page grew out of, with each move's reasoning as it was written, is
[records/reviews/2026-12-09-architecture-moves.md](records/reviews/2026-12-09-architecture-moves.md); the load-test plan
that used to be section 3 here is in [loadtest/README.md](../loadtest/README.md).

## The backend, package by package

`backend/src/tracex/` holds nine packages and one module at the root. The edge between them is a rule, and
`backend/tests/test_backend_boundaries.py` walks the import graph and fails on a forbidden edge, so a layer that reaches
where it should not is a red suite rather than a review comment. The design of the rule, and the reasoning for each
layer's contents, are [blueprint/02-architecture.md](blueprint/02-architecture.md); this is what the packages are:

| Package | Holds |
|---|---|
| `core` | settings, errors, ids, limits, the model request and response types, cursor pagination |
| `seam.py` | the one interface the engine uses to ask for model work |
| `security` | authorization, the policy table, audit, session policy |
| `infrastructure` | database and migrations, jobs and leases, the object store, secrets, rendering, observability |
| `deterministic` | the catalogue loader, planning, dispatch, normalisers, adjudication, risk, taxonomy |
| `modules` | one feature each, listed below |
| `agents` | the model gateway and providers, the profiles, the lead, the runtime, the budget |
| `engine` | the review itself: stages, the run, checkpoints, recovery, state |
| `api`, `bootstrap`, `worker` | the edge: HTTP routes, composition, the worker loop |

The direction that matters most is the agent side's: it writes exactly two tables, `review_budgets` and
`model_requests`, and the engine writes every other row. A model cannot write a finding. The engine reaching into the
agent layer is reported rather than allowed, so the seam's job stays measurable.

## The modules

One module per feature, each owning its invariants and its repository port. A route parses, authorizes and projects; the
service it calls is the same service the worker calls, which is what keeps an API answer and a worker answer the same
answer.

| Module | Owns |
|---|---|
| `identity` | accounts, passwords, sessions, lockout, password reset |
| `projects` | ownership, lifecycle, the restore window, purge |
| `assets` | the asset's identity inside a project, its declared exposure and criticality |
| `ingestion` | archive validation and extraction, the normalized snapshot, provenance |
| `inventory` | files, packages and routes read from a snapshot, with what could not be parsed |
| `code_intelligence` | the in-memory index: symbols, imports, and the route and middleware relationships the route checks read |
| `reviews` | review intent, the manifest, stage rows, status, coverage, the report body |
| `findings` | finding identity, occurrences, evidence links, dispositions, the cross-review lifecycle |
| `risk` | the assessment, the priority policy, the owner's override |
| `model_connections` | the account's provider connections, verification, rotation, the model list |
| `intake` | an OpenAPI contract, a policy document, a verified link between two artifact versions, a sanitized imported observation |
| `github_intake` | the installation, the repository and ref picker, the pinned fetch |
| `maintenance` | the purge, the expiry of abandoned uploads and raw diagnostics, the audit partition drop |
| `dependencies` | lockfile reading for the ecosystems the vocabulary names |

## The review as the engine runs it

A scan is a run of five stages, and `modules/reviews/stages.py` owns the vocabulary and every write against a stage row
(`queue`, `ensure`, `move`, `cancel_open`, `fail_open`, `fail_and_skip`, `rows`); `backend/tests/test_stage_writers.py`
fails if any other file names a write against that table. The stages are prepare source, static analysis, specialist
analysis, validating findings, publish report, each in one of `queued`, `running`, `completed`, `skipped`, `failed` or
`cancelled`.

`engine/run.py` drives them: it claims a job through `infrastructure/jobs`, reads the pinned snapshot, runs the
deterministic tools through the sandbox, asks the seam for model work, adjudicates, and publishes. `engine/checkpoints.py`
and `engine/recovery.py` let an interrupted attempt resume instead of restarting, and a claim on a job whose lease is gone
is a stale lease rather than a second run. The finding tables' writes live in `modules/findings/service.py`; coverage and
the observation and evidence writes stay in the pipeline, because they are about what was looked at rather than about a
finding.

The report body is stored as a versioned document (ADR-050), and what a reader is served is the stored report minus the
blocks the server cannot prove (ADR-044). JSON, PDF and SARIF are exports of that body, and the SARIF export is the one a
repository's code scanning can ingest.

## Agents and orchestration

The code-based Analysis Lead routes deterministic observations to bounded specialists; AGT-001 source/configuration, AGT-002 dependency, AGT-003 conditional reviewer, and AGT-004 policy reviewer for a declared policy or a declared link (`backend/src/tracex/agents/profiles/policy_reviewer/`, `agents/lead.py` `DECLARED_KINDS`, `docs/records/p63-policy-specialist.md`). Context is scoped and redacted; code sharing is opt-in. Which languages a model request may contain is data: the `model_visible` flag on each language in the engine folder's `languages.json`, read by `agents/models/scope.py`, javascript and typescript today, with the module's own set kept as the answer for a file that does not carry the flag yet and for a tree that does not carry the file at all, and a file that is present and wrong stopping the service rather than being read past. The scanner side of the same file records `analysed`, which decides the extension-to-language map of the inventory and which languages the planner analyses as source, so a language is added to the vocabulary and not to two modules. The worker uses a pinned model connection and shared review budget. The reviewer cannot turn unsupported model assertions into confirmed evidence. See [ADR-031](adr/031-specialists-lead-validation-reviewer.md), [ADR-037](adr/037-model-connection-selection-and-the-review-seam.md), [activity](foundation/review-activity.md) and [gateway](foundation/model-gateway.md).

Functional checks: route source and dependency tasks based on applicability; skip inapplicable tasks explicitly; persist observations and handoffs; validate structured responses; recover after failure without duplicate writes; combine valid findings in one report. The recorded real-model run did not exercise all three successfully. A future API specialist is design work, not a current capability.

## The frontend

`frontend/src/` is a React SPA: `app/` holds the router, the layouts and the providers; `modules/<area>/` holds one
feature each (`account`, `assessments`, `authentication`, `home`, `intake`, `landing`, `models`, `projects`, `settings`),
with `api.ts` for the calls, `hooks.ts` for the query layer and the pages and components beside them; `design-system/`
holds the token layer and the workspace primitives; `shared/` holds the API client, the UI primitives and the utilities;
`generated/` holds the types generated from the OpenAPI document and the security catalogue, both committed and checked in
CI. No component builds a URL itself: a screen goes through its module's `api.ts`, which goes through the shared client.
The frontend's own rules are in [foundation/frontend.md](foundation/frontend.md).
