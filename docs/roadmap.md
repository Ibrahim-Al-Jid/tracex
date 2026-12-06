# TraceX development roadmap
The [Blueprint](../TraceX_Blueprint/README.md) owns product scope. This tracker records engineering implementation and integration. Status is based on the repository at `ed912202` (6 December 2026), with the live runs of that date recorded under [foundation/live-runs](foundation/live-runs/): a scan in which the source specialist completed and its claim was validated, and the GitHub App intake route read end to end against the real API. Runtime checks outside those two are not performed for this page.

| Phase | Status | Scope |
|---|---|---|
| Foundation 0 | Complete | Architecture, contracts, schema, runtime |
| Phase 1 | Complete: both proofs closed on 6 December (a live run where the source specialist completed and its claim was validated, and the GitHub App intake route against real GitHub). The dependency specialist and the reviewer have not run live | Hybrid source security |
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
| O1 | Phase 6 | M1/TM1/X1 | Platform/QA | operational readiness and recovery: the dedicated analyzer host with rootless OCI isolation verified on it, a backup and restore drill against a real deployment, and the production object-store wiring; TEST-014 |
Every task has planned/in_progress/blocked/reviewed/done state. Done records implemented behavior, integration tests and updated documentation. Parallel work follows technical dependencies.


## Current work
- P2: project lifecycle, upload, account and UI paths implemented, including the password-reset completion screen (#207).
- P3: deterministic pipeline and inventory implemented; tool errors are classified and partial reports are preserved. The Semgrep exit-2 flake on loaded CI runners is open (known gaps).
- P4: four provider adapters and shared budgets implemented; provider failure paths are covered by the outage tests. The privacy decisions are recorded in ADR-019; region and hosting are Phase 6 work.
- P5: specialists, reviewer, validation and activity integrated and covered offline; the live run in which a specialist completes and its claim is validated is closed (live-runs/2026-12-06-live-run-specialist-completed.md). What remains is a live run that also exercises the reviewer and the dependency specialist (validation-ceiling.md).
- G1: read-only intake and ZIP parity implemented. Both halves have run against real GitHub on 6 Dec 2026: the App client path (3 live tests, see [GitHub live check](foundation/github-live-check.md)) and the API intake route on top of it, which read a real repository at a real commit through `POST /v1/projects/{id}/github-intakes` ([intake route record](foundation/live-runs/2026-12-06-github-intake-route.md)).
- Q1: bounded parallel execution, concurrency and Chromium checks recorded; the SEC-002, SEC-004 and SEC-010 gaps are closed by the tests added on 5 December. Accessibility is a manual audit with no automated check (known gaps).

Server-dependent work is Phase 6, the final phase, and not part of Foundation 0 or Phase 1: the dedicated analyzer host, a recovery drill against a real deployment and the production object-store wiring, all inside O1, operational readiness and recovery.

See [project status](project-status.md) for evidence and [known gaps](foundation/known-gaps.md) for detailed engineering defects. Phase completion means implemented behavior, integration, relevant functional tests and updated documentation. No dates or owners are assumed.
