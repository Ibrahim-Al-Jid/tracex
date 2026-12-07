# TraceX — Data architecture and contracts

**Status:** technical design baseline; implementation status must be verified in the product repository. **Owner:** Data architecture and contracts. [Index](README.md).

## Storage principles
PostgreSQL is the authoritative transactional store; object storage holds private immutable bytes and large outputs; secret store holds key material, never ordinary DB fields. Every project child includes project_id and account scope (direct or via enforced composite relationship). UUID/opaque IDs, timestamptz UTC, immutable version rows, schema version and content digest on artifacts. Prefer restrictive foreign keys and explicit deletion workflows. Index project_id + created_at, run_id + state, finding_id + run_id; enforce unique idempotency and fingerprint keys. Use transaction boundaries and tested migrations; do not rely on UI access checks.

## ERD (logical)
```mermaid
erDiagram
 ACCOUNT ||--o{ PROJECT : owns
 ACCOUNT ||--o{ MODEL_CONNECTION : configures
 PROJECT ||--o{ ASSET : contains
 PROJECT ||--o{ ARTIFACT : owns
 ARTIFACT ||--o{ ARTIFACT_VERSION : versions
 PROJECT ||--o{ SNAPSHOT : owns
 PROJECT ||--o{ REVIEW : requests
 REVIEW ||--o{ RUN : attempts
 RUN ||--o{ JOB : executes
 RUN ||--o{ SCOPE : defines
 RUN ||--o{ TASK_RUN : records
 SCOPE ||--o{ OBSERVATION : contains
 SCOPE ||--o{ EVIDENCE : contains
 RUN ||--o{ CANDIDATE : proposes
 CANDIDATE ||--o{ VALIDATION : receives
 PROJECT ||--o{ FINDING : tracks
 FINDING ||--o{ OCCURRENCE : appears
 RUN ||--o{ OCCURRENCE : contains
 OCCURRENCE ||--o{ FINDING_EVIDENCE : cites
 EVIDENCE ||--o{ FINDING_EVIDENCE : supports
 OCCURRENCE ||--o{ RISK_ASSESSMENT : scores
 RUN ||--o{ COVERAGE : records
 RUN ||--o{ REPORT : publishes
 FINDING ||--o{ PROPOSAL : suggests
 PROPOSAL ||--o{ APPROVAL : receives
 APPROVAL ||--o{ REMEDIATION_JOB : authorizes
 PROJECT ||--o{ AUDIT_EVENT : logs
```

## Data dictionary (logical minimum columns)
All tables have id PK unless noted. project-scoped rows use composite FK or equivalent enforced scoped query. All version records contain created_at; mutable rows also updated_at. JSONB for versioned extensible details, not for keys that require constraints. Phase 1 core tables are mandatory; others are migrations in named phase.

| Table | Key fields beyond id | Constraints / phase |
|---|---|---|
| accounts | email, password_hash, failed_login_count, locked_until, status | unique email, stored lower-cased; Phase 1 |
| model_connections | account_id, provider, secret_ref, capability, status | account FK; Phase 1 |
| projects | account_id, name, retention_policy, state | owner FK; Phase 1 |
| assets | project_id, kind, identifier, criticality | project+kind+identifier unique; Phase 1 source/Phase 2 URL |
| artifacts | project_id, asset_id, kind, label | same-project asset; Phase 1 |
| artifact_versions | artifact_id, project_id, object_key, object_version, digest, size, provenance | immutable; Phase 1 |
| source_snapshots | project_id, artifact_version_id, normalized_digest, commit_sha, inventory_ref | pinned; Phase 1 |
| reviews | project_id, request_digest, idempotency_key, requested_by | unique project+key; Phase 1 |
| review_runs | review_id, project_id, state, manifest_id, attempt, started_at, ended_at | one terminal publication per run; Phase 1 |
| run_manifests | run_id, schema_version, classifier_version, rules/tools/advisory/model/prompt versions, budgets, config_digest | immutable; Phase 1 |
| run_scopes | run_id, project_id, asset_id, snapshot_id nullable, perspective, provenance | Phase 1 scope; Phase 2 multiple scopes |
| scope_artifacts | scope_id, artifact_version_id, role | unique pair; Phase 1 |
| evidence_scope_links | left_scope_id, right_scope_id, proof_evidence_id, status, verified_by | same run/project; Phase 3 |
| jobs | run_id, state, lease_generation, lease_until, heartbeat_at, attempt, idempotency_key | fenced writes; Phase 1 |
| stage_runs | run_id, stage_id, attempt, state, timing, reason | unique run+stage+attempt; Phase 1 |
| agent_runs | stage_run_id, profile_version, budget, state, usage | Phase 1 |
| tool_runs | stage_run_id, tool_version, config_digest, raw_output_ref, state | Phase 1 |
| observations | run_id, scope_id, tool_run_id nullable, kind, rule_id, locator, normalized_payload | Phase 1 |
| evidence | run_id, scope_id, artifact_version_id, locator, content_digest, redacted_ref, provenance, source_kind | immutable; Phase 1 |
| evidence_links | observation_id, evidence_id, relation | unique tuple; Phase 1 |
| candidates | run_id, scope_id, weakness_id, origin, rationale, disposition | Phase 1 |
| candidate_evidence | candidate_id, evidence_id, role | unique pair; Phase 1 |
| validation_decisions | candidate_id, method, policy_version, status, rationale, reviewer_id nullable | append-only; Phase 1 |
| findings | project_id, fingerprint_version, fingerprint, weakness_id, remediation_state | unique project+version+fingerprint; Phase 1 |
| finding_occurrences | finding_id, run_id, scope_id, validation_state, observation_state | unique finding+run+scope; Phase 1 |
| finding_evidence | occurrence_id, evidence_id, relation | same project/run; Phase 1 |
| risk_assessments | occurrence_id, policy_version, score, vector, cvss_version, confidence, priority, rationale | score nullable; Phase 1 |
| coverage_records | run_id, scope_id, check_id, state, reason, eligible_count, reviewed_count | Phase 1 |
| run_checkpoints | run_id, stage_id, generation, state_ref | lease fenced; Phase 1 |
| cache_entries | project_id, key_digest, output_ref, versions, expires_at | scoped unique key; Phase 1 |
| project_memory | project_id, fact_ref, provenance, expiry, trust_state | verified refs only; Phase 1 history/Phase 3 extension |
| reports | run_id, schema_version, projection_digest, payload_ref | immutable final; Phase 1 |
| exports | report_id, format, object_ref, digest | same report; Phase 1 JSON/Phase 4 PDF |
| audit_events | project_id nullable, actor_id, event_type, target_id, request_id, outcome, occurred_at | append-only; Phase 1 |
| model_usage | run_id, agent_run_id, tokens_in/out, cost nullable, provider_request_ref | no raw prompts; Phase 1 |
| resource_usage | run_id, task_id, cpu_ms, elapsed_ms, bytes, tool_calls | Phase 1 |
| github_connections | account_id, install_id, permissions, state | read Phase 1; write distinct Phase 4 |
| finding_dispositions | finding_id, actor_id, state, reason | append-only; Phase 4 |
| remediation_proposals | finding_id, base_digest, diff_digest, diff_ref, target, state | Phase 4 |
| approvals | proposal_id, approver_id, base_digest, diff_digest, scope, expires_at, revoked_at | immutable grant with revocation; Phase 4 |
| verification_runs | proposal_id, run_id, expected_condition, result | Phase 4 |
| remediation_jobs | approval_id, target_repo, target_branch, expected_commit, branch, pr_ref, state | Phase 4 |
| integration_events | connection_id, delivery_id, state | unique delivery ID; Phase 4 |
| target_authorizations | project_id, asset_id, proof_ref, allowed_scope, limits, expires_at, revoked_at | Phase 5 |
| schedules | project_id, target_authorization_id nullable, cadence, next_run, enabled | trigger reauthorization; Phase 6 |
| memberships | project_id, account_id, role, state | unique pair; Phase 6 |
| security_events | project_id nullable, type, safe_details, severity | Phase 1 |

| sessions | account_id, token_hash, expires_at, revoked_at | unique token_hash; Phase 1 |
| upload_intents | project_id, object_key, expected_digest, expected_size, expires_at, state | single accepted finalization; Phase 1 |
| indexed_files | snapshot_id, path, digest, language, parse_state | unique snapshot+path; Phase 1 |
| indexed_symbols | snapshot_id, file_id, name, kind, span | snapshot-scoped; Phase 1 |
| code_edges | snapshot_id, source_id, target_id nullable, relation, resolution_state | typed endpoints; Phase 1 |
| notifications | project_id, run_id, recipient_id, state, event_id | deduplicated; Phase 4 |

## Transaction and lifecycle rules
Upload intent → finalized object version → immutable artifact version; verify actual byte count and digest before snapshot. Review creation and job enqueue one transaction. Stage commits check lease generation; final publication transaction includes coverage and risk. User-visible disposition changes append events, do not rewrite old reports. Evidence must resolve to current authorized snapshot and allowed locator; historical evidence references remain immutable. Cross-run comparison requires matching check/scope/version or explicit compatibility mapping. Deletion revokes access immediately, cancels schedules/jobs, purges object versions, secrets, caches and derived data under retention; backups expire separately. Audit retention follows policy, with sensitive identifiers minimized. Phase 6 membership changes invalidate access before next action; protect in-flight jobs.
## Physical schema conventions (normative design)
The logical dictionary above is the minimum field inventory, not executable DDL. Use UUID primary keys and foreign keys; UTC `timestamptz` for timestamps; `bigint` for byte counts, tokens and lease generations; `integer` for attempts and counts; `numeric(10,4)` for cost and `numeric(3,1)` for CVSS; `boolean` for flags; `text` for strings, digests, object keys and version identifiers; `jsonb` for explicitly structured extensible payloads. Required identifiers, states and timestamps are NOT NULL except optional evidence references, end times, unknown scores and optional enrichment. Every project-scoped entity MUST carry project_id (including child/link tables) and reference parents through composite (project_id,id) keys; run-scoped links also enforce same run_id. Unique constraints in the dictionary are mandatory. Use CHECK constraints for nonnegative counters, score range, valid states and ordered timestamps. Index all referencing foreign keys, project/state/time for reviews, run/scope/check for coverage, run/state/lease_until for jobs, finding/run for occurrences, project/created_at for audit. No cascading deletion of shared or audit records; purge in dependency order after access revocation. Migrations add tables at the phase that first uses them; preserve prior immutable reports. Foundation must implement and review exact DDL, indexes and migration tests before Phase 1; no claim that this prose is a physical schema already tested.

## Storage and object layout
Private objects use opaque project-scoped keys `projects/{project_id}/artifacts/{artifact_id}/{version_id}` and `projects/{project_id}/runs/{run_id}/{kind}/{object_id}`. Accept an immutable object version and digest; never trust a mutable upload key after finalization. Store raw source and tool outputs in restricted object storage, metadata and redacted references in DB; do not expose bucket keys to other projects. Secrets are managed references, not database plaintext. Source content and customer data never enter Git. Orphan cleanup reconciles committed metadata with objects; deletion revokes access first. Retention is owned by [platform security](../../TraceX_Blueprint/06-platform-security.md).

## REST interface baseline
All project operations use `/v1/projects/{project_id}` as prefix (P); account operations use `/v1`. UI calls scans Reviews. IDs are opaque strings serialized from UUIDs; UTC ISO timestamps; JSON snake_case; cursor pagination with bounded page sizes. All mutations with side effects use Idempotency-Key and payload digest; reuse with different payload returns 409. Every endpoint derives actor from verified session, not client-supplied account ID. JSON schema validation and authorization precede side effects. P1 produces executable OpenAPI and verifies examples; these are the design contracts.

| Contract | Method and path | Request → successful response | phase |
|---|---|---|---|
| CTR-001 | GET /v1/session; POST /v1/logout | session → account/profile/CSRF token; logout → 204 | Phase 1 |
| CTR-002 | GET/POST /v1/projects; GET/PATCH/DELETE P | name/settings → project; deletion → 202 purge job | Phase 1 |
| CTR-003 | GET/POST P/assets | kind, identifier, criticality → asset | Phase 1 |
| CTR-004 | POST P/upload-intents; POST P/artifacts/finalize; GET P/artifacts | size/digest/kind → intent; accepted object version → immutable artifact version | Phase 1 |
| CTR-005 | GET/POST /v1/model-connections; DELETE /v1/model-connections/{id}; GET /v1/model-connections/{id}/models | provider/key → redacted connection metadata; model capabilities | Phase 1 |
| CTR-006 | GET/POST /v1/github/installations; GET P/repositories | installation callback/selection → authorized repo metadata | Phase 1 |
| CTR-007 | POST P/scans; GET P/scans; GET P/scans/{id} | source, model selection, budget → 202 scan_id and status | Phase 1 |
| CTR-008 | GET P/scans/{id}/status; POST P/scans/{id}/cancel | public activity projection; cancel → 202 or 409 terminal | Phase 1 |
| CTR-009 | GET P/scans/{id}/report; GET P/scans/{id}/findings; GET P/scans/{id}/evidence/{eid} | saved projection, paginated findings, redacted evidence | Phase 1 |
| CTR-010 | GET P/scans/{id}/export?format=json | saved report export; authorized stream | Phase 1 |
| CTR-011 | POST P/observations; POST P/contracts | sanitized records or accepted artifact → versioned artifact | Phase 2 |
| CTR-012 | POST P/policies; POST P/evidence-links | versioned policy or scoped link proof → pending/verified/rejected | Phase 3 |
| CTR-013 | POST P/scans/{id}/questions | question, selected finding → answer with evidence IDs or abstention | Phase 3 |
| CTR-014 | GET P/comparisons; PATCH P/findings/{id}/disposition; GET P/scans/{id}/export?format=pdf | run IDs or disposition/reason → comparison or audited status | Phase 4 |
| CTR-015 | POST P/proposals; POST P/proposals/{id}/approvals; POST P/remediation-jobs | exact base/diff/expiry → proposal, approval, 202 job | Phase 4 |
| CTR-016 | POST P/target-authorizations; POST P/live-reviews; POST P/live-reviews/{id}/stop | approved target/grant/plan → bounded review or stop | Phase 5 |
| CTR-017 | GET/POST/PATCH P/schedules; DELETE P/schedules/{id} | schedule and scope → versioned schedule | Phase 6 |
| CTR-018 | GET/POST P/members; PATCH/DELETE P/members/{id} | invitation/role → membership or revocation | Phase 6 |
Errors: 400 malformed, 401 unauthenticated, 404 inaccessible resource, 409 conflicting or stale state, 413 limit, 422 schema/unsupported, 429 quota, 503 transient unavailable. Shape `{code,message,request_id,retryable}`; never expose traces or secrets. Auth routes (`POST /auth/register`, `/auth/login`, `/auth/password-reset/request` and `/auth/password-reset/confirm`) are server routes under `/auth/`; none takes a redirect destination. 

## Shared internal contracts
| ID | Required fields and constraints |
|---|---|
| CTR-019 ReviewManifest | run_id, project_id, actor_id, artifact versions/digests, scope IDs, plan version, registry/rule/tool/knowledge/model/prompt/policy versions, budgets, effective configuration digest; immutable |
| CTR-020 Task | task_id, run_id, scope_id, stage, dependencies, typed input references, required flag, budget, attempt, lease generation; DAG acyclic |
| CTR-021 ToolRequest/Result | tool ID/version, authorized scope, snapshot reference, approved config, timeout; result status, observations, raw output reference, coverage and usage; no arbitrary commands |
| CTR-022 AgentMessage | run/project/task/scope IDs, agent/profile version, evidence IDs, allowed capability IDs, candidates, rationale, limitations, disposition, usage; schema checked and bounded |
| CTR-023 Observation | observation ID, run/scope, source/tool/agent version, check ID, normalized locator, claim type, payload digest and coverage state |
| CTR-024 Evidence | evidence ID, run/scope, artifact version, source kind, locator (file+span, contract pointer, package or observation ID), content digest, redacted reference, captured_at, provenance; resolvable |
| CTR-025 Candidate | candidate ID, scope, weakness ID, origin, claim, evidence references with roles, rationale, limitations; no publication authority |
| CTR-026 ValidationDecision | candidate ID, policy version, method, evidence level, state, predicate results, contradictory evidence and rationale; append-only |
| CTR-027 Finding | stable finding ID, occurrence ID, scope/asset/revision, weakness and optional advisory IDs, title, root cause locator, fingerprint/version, validation and remediation states, observation state, evidence IDs, risk reference, recommendation/limitations |
| CTR-028 RiskAssessment | occurrence, policy version, CVSS version/vector/score nullable, severity, confidence, exposure, asset criticality, dated advisory enrichment, priority, rationale, missing metrics |
| CTR-029 Report | schema_version, run ID, status, snapshot and scopes, coverage counts and exclusions, findings and risk projections, manifest reference, generated_at; immutable final |
| CTR-030 Coverage | scope/check/capability IDs, eligible/reviewed counts, state, reason, version; distinguish unsupported, not applicable, skipped, failed, budget-limited, executed |
| CTR-031 Approval | actor, project, action, repository/target if applicable, base digest, exact diff or plan digest, expiry, status, policy version; reauthorize at action time |
All IDs must resolve within authorized scope. Model output may propose references but cannot create trusted evidence without resolution. Internal events record event ID, schema version, actor, run, time, request ID, type and safe payload. Use transactional outbox if external notification delivery is needed; consumers deduplicate by event ID. Schema changes are additive by default; breaking changes require version bump, migration and consumer tests. Generated OpenAPI and backend executable contracts become authoritative implementation artifacts after review, not independently hand-written frontend equivalents.

## Phase 1 physical-design elaboration and interface acceptance
The following design rules refine the logical dictionary without claiming that executable migrations or OpenAPI already exist. Foundation P1 must translate the dictionary into reviewed SQLAlchemy/Alembic definitions and executable OpenAPI, test them and update this document for any changed contract.

| Entity group | Key constraints and transaction requirements |
|---|---|
| accounts and sessions | unique email; password stored only as an argon2id hash; session expiry and revocation; session secret stored as non-reversible reference/hash where applicable |
| projects and assets | project owner reference; unique asset identity within project/environment where defined; authorization not inferred from opaque IDs |
| artifacts and versions | composite ownership; immutable accepted object version, digest and size; finalize cannot switch bytes on retry |
| reviews and jobs | review/job creation atomic; idempotency record scoped to actor/action/project; unique active claim generation; indexed eligible job state and lease |
| manifests and stage runs | immutable manifest per run; stable stage/task identity plus attempt; reject stale generation on all publication writes |
| observations and evidence | same project/run/scope references; validated locator and digest; immutable evidence provenance |
| candidates and validation decisions | append-only decisions with policy version; candidate references must resolve in run; no direct model writes |
| findings and occurrences | stable fingerprint identity within project/asset; occurrence unique per finding/run; preserve historical locator and version |
| risk and reports | assessment binds occurrence and policy version; final report committed with coverage; unique final publication per run |
| model connections and usage | secret reference only; scoped connection; immutable usage per attempt and actual/unknown cost |

### API behavior and examples
All examples are illustrative payloads, not a substitute for the authoritative contract register above. Backend validation remains authoritative; generated client types follow the implemented schema. Define maximum lengths, enum values, nullability, pagination and error examples in P1. API contract tests must exercise both normal and denied paths for each enabled endpoint.

```json
{"artifact_kind":"zip","size_bytes":1024,"sha256":"<verified-sha256>"}
```
Upload intent uses the requested size and digest; finalize must verify the actual immutable object version and byte digest before returning a source artifact reference. A review request references accepted artifact versions and selected model connection (if AI enabled), not a mutable upload path or arbitrary tool commands. The review creation response returns a stable scan identifier and queued status; retries with the same idempotency key and payload resolve consistently. A status response projects only safe public stage/task states and coverage; an inaccessible review returns the same safe denial shape regardless of whether it exists. A report request returns the immutable saved projection when available, never triggers new model inference. Cancellation is an explicit mutation and cannot rewrite a completed report. Contract tests cover schema errors, duplicate keys, pagination, cross-project IDs, CSRF, stale state, terminal cancellation and partial reports.

### Data integrity verification
Test migrations on empty and prior supported schema; validate composite foreign keys with deliberately mismatched project and run identifiers. Exercise concurrent job claims, stale lease writes, duplicate finalization, failed transactions, object-store orphan reconciliation and deletion. Check that report exports use the same stored occurrence, evidence and risk identifiers. Database backups and object versions must be restored together and verified against digests. Do not infer successful deletion of external provider data from deletion of local records; document provider retention separately.
