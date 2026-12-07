# TraceX — Engineering testing and integration

[Index](README.md). Owner: Engineering QA.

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

## Repository checks that run on every change
Besides the test families above, the repository holds checks whose subject is the repository itself. All but one fail a change rather than warning about it:

| Check | What it refuses |
|---|---|
| generated OpenAPI and TypeScript types | a committed contract that no longer matches the app |
| documentation paths | a document that names a repository path which does not exist, so a move has to update every reference in the same change |
| change size | a change that adds far more files or bytes than a normal one, unless it carries the `large-change` label; deleting never counts |
| requirements traceability | a Blueprint requirement with no traceability row, a row naming a requirement or a file that does not exist, and a row claiming proof it does not have |
| coverage matrix | a committed coverage page that disagrees with the registry |
| secret scan | a credential in the working tree or the history, with the allowlist read from the repository |
| migration rollback | a migration that cannot be rolled back on the previous schema |
| isolation suite | a sandbox that lets a tool out of its limits on the selected runtime |
| image scan | nothing yet: it reports the HIGH and CRITICAL findings that have a fix, and fails only when its gate is turned on. It runs inside the job that builds the images rather than on a runner of its own, and it is report-only because the base images are moving tags that carry fixed findings this repository cannot fix by itself; the condition for turning the gate on is recorded in the image-scan notes |

A check that cannot run is a failure, not a skip: the test suite refuses a test skipped for a missing tool, the backend shards must add up to exactly what a full collection finds, and the analyzer end-to-end tests are split in two with a job that checks the parts add up to the whole selection with no file run twice. Documentation that describes what happened rather than what the tree holds opens with a marker and is exempt from the path check; the design chapters are exempt for the same reason, because they describe the layout the product is meant to have.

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
Generate the inventory from the capability registry, tool definitions, specialist profiles and executable tests. For each capability record stable ID, weakness ID, input kind, language/framework/version, check IDs, tool and optional agent IDs, evidence predicate, known limitations, implementation state and test references. Record actual run coverage separately: selected, executed, skipped, failed, unsupported and budget-limited. List installed tool versions and enabled rules, not the vendor's entire advertised catalog. Maintain one canonical registry rather than a competing hand-edited matrix: the coverage page is generated from the registry by `scripts/generate_coverage_matrix.py` and CI compares it byte for byte, so the page cannot drift from the records that produced it.
