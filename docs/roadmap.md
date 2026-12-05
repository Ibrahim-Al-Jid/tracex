# TraceX development roadmap
The [Blueprint](../TraceX_Blueprint/README.md) owns product scope. This tracker records engineering implementation and integration. Status is based on the supplied repository snapshot dated 5 December 2026; no fresh runtime checks were performed.

| Phase | Status | Scope |
|---|---|---|
| Foundation 0 | Recorded done; residual infrastructure gaps | Architecture, contracts, schema, runtime |
| Phase 1 | In progress — substantial implementation | Hybrid source security |
| Phase 2 | Planned | API evidence and contract security |
| Phase 3 | Planned | Context, policies and Ask TraceX |
| Phase 4 | Planned | Finding lifecycle and remediation |
| Phase 5 | Planned | Authorized dynamic analysis |
| Phase 6 | Planned | Integrated platform and expansion |

## Work packages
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
| O1 | Phase 6 | M1/TM1/X1 | Platform/QA | operational readiness and recovery; TEST-014 |
Every task has planned/in_progress/blocked/reviewed/done state. Done records implemented behavior, integration tests and updated documentation. Parallel work follows technical dependencies.


## Current work
- P2: project lifecycle, upload, account and UI paths implemented; password-reset completion UI remains open.
- P3: deterministic pipeline and inventory implemented; fix tool-error classification and partial report preservation.
- P4: four provider adapters and shared budgets implemented; verify privacy configuration and failure handling.
- P5: specialists and activity integrated; complete valid reviewer output, multi-specialist functional journey and recovery tests.
- G1: read-only intake and ZIP parity implemented; real GitHub checks recorded in [GitHub live check](foundation/github-live-check.md).
- Q1: bounded parallel execution and Chromium checks recorded; remaining security regression, process isolation and recovery work stays visible.

See [project status](project-status.md) for evidence and [known gaps](foundation/known-gaps.md) for detailed engineering defects. Phase completion means implemented behavior, integration, relevant functional tests and updated documentation. No dates or owners are assumed.
