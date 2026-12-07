# TraceX — Engineering testing and integration

[Index](../docs/blueprint/README.md). Owner: Engineering QA.

## Quality assurance register
| Test ID | Test family | Acceptance |
|---|---|---|
| TEST-001 | Identity/project UI and API | ownership, logout, mobile and keyboard paths |
| TEST-002 | Ingestion/parity | invalid archive, immutable bytes, equivalent ZIP/GitHub |
| TEST-003 | Model gateway | verified model, malformed response, canary redaction, failure fallback |
| TEST-004 | Worker and contracts | retries, fencing, cancellation, schema drift, partial reporting |
| TEST-005 | Code intelligence/capability | unresolved symbols, framework exclusions, registry references |
| TEST-006 | Evidence and risk | invalid locators, conflicting evidence, dedup, unknown CVSS and reference vectors |
| TEST-007 | API artifacts | blocked remote refs, stale observations, no implicit live request |
| TEST-008 | Cross-artifact and assistant | unverified links, citations, abstention, scope denial |
| TEST-009 | History and remediation | comparison compatibility, exact diff, revoke, single PR, merge vs fix |
| TEST-010 | Live boundary | lab scope, expiry, cancellation and deny egress |
| TEST-011 | Scheduled/team operations | trigger reauthorization, revoked members, advisory pinning |
| TEST-012 | Platform security | all SEC invariants, malicious inputs, memory and runtime isolation |
| TEST-013 | Capability integration and resource limits | registry routing, positive/clean fixtures, bounded calls, timeouts and resource enforcement |
| TEST-014 | Deployment/recovery | migration, restore, rollback, readiness and audit |
| TEST-015 | Frontend and exports | accessibility, routes, session expiry, generated types, report parity |
Use pytest for units/integration and canned model responses; Vitest/React Testing Library for component tests, Playwright for E2E, contract tests for generated OpenAPI and fixtures. Run isolation tests on actual selected runtime. Manual accessibility checks complement automation. Test families link to requirements in delivery.

## Integration verification
| Scenario | Expected behavior |
|---|---|
| ZIP or GitHub → review → report | immutable snapshot, applicable plan, executed tasks and saved report visible in UI |
| Rules-only operation | tools execute and publish attributable results without model calls |
| Hybrid operation | real configured provider receives scoped context; specialist output is validated, merged with tool results and recorded in activity |
| Multiple specialists | orchestrator dispatches independent work, passes typed evidence references to dependent tasks, preserves shared run state and rejects invalid handoffs |
| Provider or tool failure | bounded retry where appropriate; preserve valid results, show failed coverage, mark partial or failed truthfully |
| Unsupported language or absent prerequisites | skip with reason, never represent skipped work as clean |
| Cancellation and revocation | no subsequent unauthorized dispatch; stale lease cannot publish |

Use small synthetic fixtures with explicit expected behavior, including invalid inputs and negative authorization paths. A canned model response verifies contracts; a configured real-provider smoke test verifies the actual connection and handoff, not detection quality. Keep test credentials out of source control. Record test IDs, relevant configuration, expected and actual outcomes, and defects. Do not invent a passing result.

## Coverage and integration inventory
Generate the inventory from the capability registry, tool definitions, specialist profiles and executable tests. For each capability record stable ID, weakness ID, input kind, language/framework/version, check IDs, tool and optional agent IDs, evidence predicate, known limitations, implementation state and test references. Record actual run coverage separately: selected, executed, skipped, failed, unsupported and budget-limited. List installed tool versions and enabled rules, not the vendor's entire advertised catalog. Maintain one canonical registry rather than a competing hand-edited matrix.
