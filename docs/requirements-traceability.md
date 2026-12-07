# Requirements traceability

Canonical source: the requirements register in [Blueprint 01-product](blueprint/01-product.md) and the traceability table in [Blueprint 08-delivery](blueprint/08-delivery.md). A row states what in the repository proves the requirement today; it is not a record of a test execution, which lives in the dated records under `docs/records/live-runs/`. `scripts/check_traceability.py` fails when a requirement has no row, when a row names a file that does not exist, and when a row claims more proof than it has.

Status, one per row: `proved` (a module and at least one test file prove it), `partial` (the part that exists is named, and what is missing is named with where it is recorded), `unproven` (no module or test file proves it yet, and the row points at the gap ledger). `n/a` in Story or Task(s) means the Blueprint assigns none to that requirement.

| Requirement | Story | Task(s) | Test(s) | Status | Proved by |
|---|---|---|---|---|---|
| REQ-001 | TRX-01 | P2 | TEST-001/015 | proved | `apps/web/src/pages/HomePage.tsx`, `apps/web/src/layouts/Sidebar.tsx`, `apps/web/src/layouts/AppLayout.tsx`, `apps/web/src/features/auth/AuthPanel.tsx`; tests `apps/web/src/pages/HomePage.test.tsx`, `apps/web/src/features/auth/auth-panel.test.tsx`, `apps/web/e2e/landing.spec.ts`, `apps/web/e2e/navigation.spec.ts`, `backend/tests/test_api_core.py` |
| REQ-002 | TRX-02 | P2 | TEST-001 | partial | Create, list, rename and delete with the 48-hour restore window: `backend/src/tracex/modules/projects/service.py`, `backend/src/tracex/api/routes_projects.py`, `backend/tests/test_project_delete.py`, `backend/tests/test_project_restore.py`. No archive state exists for a project or an asset (`docs/foundation/known-gaps.md`). |
| REQ-003 | TRX-03 | P2/P3 | TEST-002 | proved | `backend/src/tracex/modules/ingestion/service.py`, `backend/src/tracex/modules/ingestion/validators/archive.py`, `backend/src/tracex/api/routes_uploads.py`; tests `backend/tests/test_upload_hardening.py`, `backend/tests/test_upload_order.py`, `backend/tests/test_archive_stream.py`, `backend/tests/test_inventory.py` |
| REQ-004 | TRX-07 | G1 | TEST-002 | proved | `backend/src/tracex/modules/github_intake/client.py`, `backend/src/tracex/modules/github_intake/service.py`, `backend/src/tracex/api/routes_github.py`; tests `backend/tests/test_github_installations.py`, `backend/tests/test_github_intake.py`, `backend/tests/test_github_zip_parity.py` |
| REQ-005 | TRX-04 | P4 | TEST-003 | proved | `backend/src/tracex/modules/model_connections/verification.py`, `backend/src/tracex/modules/model_connections/selection.py`, `backend/src/tracex/api/routes_extra.py`, `apps/web/src/features/scans/ModelConnectionPicker.tsx`; tests `backend/tests/test_d2_verification.py`, `backend/tests/test_api_extra.py`, `apps/web/src/features/models/connection-form.test.tsx` |
| REQ-006 | TRX-03/18 | P3/P5 | TEST-005 | proved | `backend/src/tracex/intelligence/tools/applicability.py`, `backend/src/tracex/modules/reviews/pipeline.py`; tests `backend/tests/test_registry_manifests.py`, `backend/tests/test_framework_scope.py`, `backend/tests/test_report_unnamed_coverage.py` |
| REQ-007 | TRX-05 | P5/Q1 | TEST-004 | proved | `backend/src/tracex/infrastructure/jobs/leases.py`, `backend/src/tracex/modules/reviews/service.py`, `backend/src/tracex/modules/reviews/status.py`; tests `backend/tests/test_lease_reclaim.py`, `backend/tests/test_stop_and_job_states.py`, `backend/tests/test_worker_attempts.py`, `backend/tests/test_status_contract.py` |
| REQ-008 | TRX-18 | P3/P5 | TEST-006/012 | proved | `backend/src/tracex/intelligence/orchestration/lead.py`, `backend/src/tracex/intelligence/orchestration/units.py`, `backend/src/tracex/modules/validation/policy.py`, `backend/src/tracex/intelligence/models/outage.py`; tests `backend/tests/test_d5_specialists.py`, `backend/tests/test_r15_gate.py`, `backend/tests/test_d4_outage.py`, `backend/tests/test_sec002_forged_tool_request.py` |
| REQ-009 | TRX-06 | P3/P5 | TEST-006 | proved | `backend/src/tracex/modules/findings/identity.py`, `backend/src/tracex/modules/risk/policy.py`, `backend/src/tracex/modules/reviews/coverage.py`; tests `backend/tests/test_findings_identity.py`, `backend/tests/test_risk_and_lifecycle.py`, `backend/tests/test_risk_exposure.py` |
| REQ-010 | TRX-06 | P3 | TEST-015 | partial | JSON export, cursor pagination and the evidence explorer: `backend/src/tracex/api/routes_extra.py`, `backend/src/tracex/core/pagination.py`, `apps/web/src/pages/EvidencePage.tsx`, `apps/web/src/pages/ReportPage.tsx`, `backend/tests/test_pagination.py`, `apps/web/src/features/findings/evidence-explorer.test.tsx`. A guidance field is not built (`docs/foundation/known-gaps.md`). |
| REQ-011 | TRX-09 | E1 | TEST-007 | partial | Asset registration is built: `backend/src/tracex/modules/assets/service.py`, `backend/tests/test_api_core.py`. OpenAPI and sanitized observation intake are Phase 2 and not built (`docs/foundation/known-gaps.md`). |
| REQ-012 | TRX-10 | P6 | TEST-008 | unproven | Phase 3 is planned and no module or test exists for it (`docs/foundation/known-gaps.md`). |
| REQ-013 | TRX-11 | T1 | TEST-008 | unproven | Phase 3 is planned and no module or test exists for it (`docs/foundation/known-gaps.md`). |
| REQ-014 | TRX-12/13 | C1 | TEST-009/015 | partial | The missing-finding state across runs and the priority override are built: `backend/src/tracex/modules/findings/lifecycle.py`, `backend/src/tracex/modules/risk/overrides.py`, `backend/tests/test_risk_and_lifecycle.py`. The comparison export and the PDF are not (`docs/foundation/known-gaps.md`). |
| REQ-015 | TRX-13 | C1 | TEST-009 | unproven | Phase 4 is planned and no module or test exists for it (`docs/foundation/known-gaps.md`). |
| REQ-016 | TRX-14 | F1 | TEST-009 | unproven | Phase 4 is planned and no module or test exists for it (`docs/foundation/known-gaps.md`). |
| REQ-017 | TRX-15 | F2 | TEST-009 | unproven | Phase 4 is planned and no module or test exists for it (`docs/foundation/known-gaps.md`). |
| REQ-018 | TRX-21 | D1/D2 | TEST-010/012 | unproven | Phase 5 is planned and no module or test exists for it (`docs/foundation/known-gaps.md`). |
| REQ-019 | TRX-19/22 | M1 | TEST-011 | partial | The advisory refresh is built and scheduled: `scripts/advisory_snapshot.py`, `.github/workflows/advisory-refresh.yml`, `backend/tests/test_dependency_scan.py`. Scheduled reviews are Phase 6 and not built (`docs/foundation/known-gaps.md`). |
| REQ-020 | TRX-17 | TM1 | TEST-011 | unproven | Phase 6 is planned and no module or test exists for it (`docs/foundation/known-gaps.md`). |
| REQ-021 | TRX-16/20 | P3/X1 | TEST-005/013 |
| REQ-022 | TRX-23 | P1/Q1/O1/O3 and every phase | TEST-012/014 |
| REQ-023 | TRX-08 | Q1 and every phase | TEST-004/015 |
| REQ-024 | TRX-24 | P3 | TEST-005 |
| REQ-025 | TRX-25 | P3 | TEST-005 |
| REQ-026 | TRX-26 | P2 | TEST-015 |
| REQ-027 | TRX-23 | O1/O3 | TEST-014 |

NFR-001/007 → TEST-012; NFR-002 → TEST-004; NFR-003 → TEST-013; NFR-005 → TEST-005/006; NFR-004 → TEST-015; NFR-006 → TEST-004/014; NFR-008 → TEST-014. Story IDs TRX-01 through TRX-23 are retained; TRX-24–26 cover added capabilities. Requirements own acceptance behavior; tests own test families; tasks own implementation timing.
