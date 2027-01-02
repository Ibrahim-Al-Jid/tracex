# TraceX — Data and contracts

**Design baseline.** Owns what is stored, what the API promises, and the typed contracts that cross a module boundary.
[Index](README.md).

## Storage

PostgreSQL is the authoritative transactional store. Private object storage holds the bytes: source archives, extracted
snapshots and the raw output a tool run keeps. A secret store holds key material and nothing else. No customer source,
secret or raw prompt enters Git.

Rules that hold for every table:

- Every project-scoped row carries `project_id`, directly or through an enforced composite relationship, so a scoped
  query cannot return another account's row.
- Identifiers are opaque UUIDs; timestamps are `timestamptz` in UTC; artifacts and reports carry a content digest.
- Version rows are immutable: an accepted artifact version, a run manifest, a published report and an evidence row are
  never edited. A correction is a new row.
- A table exists because a query reads it. Two tables that nothing read were dropped, and the rule that follows is the
  reason: a table nothing writes is worse than an absent one, because a reader plans on it. The code index is built and
  read in memory and is not persisted; the finding history is the findings store; audit is the record of refusals.
- Schema changes go through migrations only ([ADR-011](../adr/011-schema-only-through-migrations.md)), and a migration
  must roll back on the previous schema.

## The tables, by area

| Area | Tables | Invariant |
|---|---|---|
| Identity | `accounts`, `sessions`, `password_reset_tokens` | one account per email, lower-cased; a password is an argon2id hash; a session is stored hashed and revoked on logout |
| Projects | `projects` | owned by one account; a deleted project keeps a restore window and is then purged |
| Source | `assets`, `artifacts`, `artifact_versions`, `source_snapshots`, `upload_intents`, `indexed_files` | an artifact version is immutable and pinned by digest; a finalize cannot switch bytes; identical bytes are stored once per project |
| GitHub | `github_connections` | one installation per account, read-only; the install state is bound to the session that started it |
| Reviews | `reviews`, `review_runs`, `run_manifests`, `run_scopes`, `scope_artifacts`, `jobs`, `stage_runs`, `agent_runs`, `tool_runs`, `run_checkpoints`, `resource_usage`, `model_usage` | one terminal publication per run, under the current lease generation; the manifest is frozen before analysis |
| Budget | `review_budgets`, `model_requests` | the ceilings are enforced by the statement that spends a call; the duplicate guard is unique per run, attempt and request id |
| Expired objects | `pending_object_deletions` | detaching a diagnostic, stored export or cached result enqueues its exact version in the same transaction. An idempotent storage acknowledgement retires the request. |
| Analysis | `observations`, `evidence`, `evidence_links`, `candidates`, `candidate_evidence`, `validation_decisions`, `coverage_records` | an evidence locator resolves in the snapshot it names; a validation decision is append-only; a coverage row is per check and per target |
| Findings | `findings`, `finding_occurrences`, `finding_evidence`, `risk_assessments`, `finding_overrides`, `finding_dispositions` | a finding is identified by a fingerprint stable across runs; an occurrence pins one run and one scope; a disposition is append-only and the newest row is in force |
| Intake | `imported_observations`, `artifact_links` | an imported observation is its own record, never a run observation with a flag (ADR-056); a link names two artifact versions and is verified against both stored digests (ADR-057) |
| Reports | `reports`, `exports` | a report body is immutable and versioned; an export records what was produced and its digest |
| Platform | `audit_events`, `idempotency_records`, `rate_limit_buckets`, `model_connections`, `model_connection_verification_history` | audit is append-only and partitioned by month; an idempotency key is unique per actor and action; a rate-limit bucket is shared across API processes |

The physical schema is `backend/migrations/`; this table is the logical minimum a reader needs to understand the
invariants. The migration head is whatever `backend/migrations/versions/` holds, and the one recorded rollback is in
the [R1 live-run record](../records/live-runs/2026-12-05-r1-never-run-checks.md).

## Deletion and retention

Deleting a project revokes access at once, stops its jobs, and queues a purge. The project is restorable for the window
`project_purge_grace_seconds` names, and after that the purge removes its rows, its object versions and its derived
data; audit rows survive with the project reference cleared. A pass runs on an interval, so the window is a minimum
rather than a promise, and a deployment that never starts the maintenance service purges nothing.

The values live in `configs/limits.json`: a 48-hour restore window, 365 days of audit and 30 days of raw diagnostics.
All three are enforced by the maintenance pass, which drops the month partitions outside the audit window, deletes the
tool output past the diagnostic window, and purges a project whose window has closed.

## The API

The API answers under `/v1` for account and project operations, and under `/auth/` for registration, sign-in and
password reset. Operations fall into three access scopes, and a project is not an attribute of all of them: `public` for
the operations that answer before a session exists, `pre-session` for the ones that establish one, and `account` for the
ones that act on the caller's own record. Everything else is project-scoped under `/v1/projects/{project_id}`, where the
check is that the project belongs to the caller. [Security](../security.md) carries the matrix of every route against
its scope.

| Rule | Design |
|---|---|
| Identity | Every route derives the actor from the verified session. No route accepts an account id from the client. |
| Authorization | Every route has a row in the policy table, which states who may call it and what ownership it proves. A route without a row fails the check ([platform security](06-platform-security.md)). |
| Errors | `{code, message, request_id, retryable}`. 400 malformed, 401 unauthenticated, 403 forbidden, 404 inaccessible, 409 conflicting or stale, 413 over a limit, 422 schema or unsupported, 429 quota, 503 transient. |
| Foreign objects | A foreign id and a nonexistent one answer the same 404, so the API never confirms that someone else's id exists. |
| Mutations | A signed-in mutation carries an `Origin` on the allow list and a CSRF token bound to the session. |
| Idempotency | A mutation that can write twice on a retry requires `Idempotency-Key`, and the same key with a different payload is a 409 ([ADR-026](../adr/026-idempotency-keys.md)). Not every mutation is keyed: the `/v1` mutations that are exempt, with the reason each needs none, and the pre-session `/auth` mutations the rule does not reach, are named one by one in [the idempotency reference](../foundation/idempotency.md), and `backend/tests/test_openapi_contract.py` holds that list to the committed contract in both directions. |
| Lists | Cursor pagination with a bounded page size ([ADR-022](../adr/022-cursor-pagination.md)). |
| Time and shape | UTC ISO timestamps, snake_case JSON, opaque ids serialized from UUIDs. |
| Documents | The report body, its JSON export and its PDF are documents, not JSON models; they carry their own content type and digest ([ADR-050](../adr/050-the-report-body-stays-a-versioned-document-for-r1.md)). |

The list of routes the API answers, and the authorization each enforces, is generated from the policy table and
published in [security](../security.md); the committed OpenAPI document in `contracts/openapi/` is the contract the web
types are generated from. This chapter does not restate either list, because a hand-kept route table is a second source
of truth that drifts the moment a route is added.

## Shared contracts

These cross a module boundary and are typed in code. They are the vocabulary the engine, the modules and the API share.

| ID | Contract | Required |
|---|---|---|
| CTR-019 | ReviewManifest | run, project, actor, artifact versions and digests, scopes, plan and registry versions, tool, knowledge, model and prompt versions, budgets, effective configuration digest; immutable |
| CTR-020 | Task | task, run, scope, stage, dependencies, typed inputs, required flag, budget, attempt, lease generation; acyclic |
| CTR-021 | ToolRequest and ToolResult | tool and version, authorized scope, snapshot reference, approved configuration, timeout; result status, observations, raw output reference, coverage, usage |
| CTR-022 | AgentMessage | run, project, task and scope, profile version, evidence ids, allowed capabilities, candidates, rationale, limitations, usage |
| CTR-023 | Observation | run and scope, source, tool or agent version, capability and rule, normalized locator, claim, payload digest, coverage state |
| CTR-024 | Evidence | run and scope, artifact version, source kind, locator, content digest, redacted reference, capture time, provenance |
| CTR-025 | Candidate | scope, weakness, origin, claim, evidence references with roles, rationale, limitations |
| CTR-026 | ValidationDecision | candidate, policy version, method, evidence level, state, predicate results, contradicting evidence, rationale; append-only |
| CTR-027 | Finding | stable identity, occurrence, scope, asset, revision, weakness, title, root-cause locator, validation state, the newest disposition and whether it is in force, evidence ids, risk reference, recommendation, limitations |
| CTR-028 | RiskAssessment | occurrence, policy version, severity, confidence, exposure, criticality, advisory enrichment, priority, rationale; the CVSS version, vector, score and missing-metrics fields are part of the contract and the build leaves them null, because severity is the weakness record's default (see [evidence and risk](05-evidence-and-risk.md)) |
| CTR-029 | Report | schema version, run, status, snapshot and scopes, coverage counts and exclusions, findings and risk projections, manifest reference, generated time; immutable |
| CTR-030 | Coverage | scope, check, capability, target, eligible and reviewed counts, state, reason, version |
| CTR-031 | Approval | actor, project, action, target, base digest, exact diff or plan digest, expiry, status, policy version; rechecked at the action |

Model output may propose a reference; it cannot create evidence. A reference becomes evidence only by resolving in the
snapshot it names, and [evidence and risk](05-evidence-and-risk.md) owns that rule.

## The report body

One report body is written per published review and never rewritten. It carries the schema version, the run, the
status, the snapshot and the scopes, the findings with their risk projections, the coverage counts and the exclusions,
and the limitations. The PDF, the JSON export and the SARIF export all render from that body and nothing else, so they
cannot disagree about the review they describe.

The body carries a finding's code block only when the block was read from the snapshot the review ran on, masked, and
stored at publish inside one budget for the whole report; a block that fails its digest check is not stored and the
limitations say how many were left out ([ADR-043](../adr/043-a-finding-code-block-is-stored-in-the-report-body.md)).
The body therefore holds source text, and every consumer treats it as such
([ADR-044](../adr/044-a-report-served-is-the-stored-report-minus-unprovable-blocks.md)).
