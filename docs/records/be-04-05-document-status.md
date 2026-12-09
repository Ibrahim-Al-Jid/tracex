# BE-04.05 document status and deferrals, 9 December 2026

What this pass did to each document the task names, and every deferral with the owner and gate the text already states.
Nothing here is a new owner or a new gate.

## Documents

| Document | Status in this pass | Reason |
|---|---|---|
| `docs/operations.md` | updated | three deployment notes, the metric label and not-exported statements, the stats tables, the one-shot alert check; each claim checked against the code named in the commit |
| `docs/security.md` | updated | points at the three deployment notes; the two generated matrices were not touched |
| `README.md` | updated | the proxy prerequisite |
| `docs/quality.md` | updated | the CI job map, the way to run the suite, the skip report |
| `docs/blueprint/04-intelligence.md` | updated | tool ownership and the two rules for an unregistered and an unowned observation (wording from the other lane's author, credited in the commits) |
| `docs/testing/skip-guards.md` | added | the skips of one green run and the tests that guard skip handling |
| `docs/architecture.md`, `docs/status.md`, `docs/gaps.md`, `docs/requirements-traceability.md`, the ADRs, the backend developer guide | **not reviewed against the code in this pass** | not recorded as unchanged for a reason, because no reason was established. NOT RUN |

One known stale statement, found by the register work: `docs/gaps.md` line 135 says `_known_observations` is kept for
test parity, and no test references it (see `docs/records/deletion-register.md`, row 1). It is not edited here.

## Deferrals

The roadmap table in `docs/status.md` already carries an owner role and a dependency for every Phase 2 to Phase 6 task
(E1 to E5, P6, T1, C1, F1, F2, D1, D2, M1, TM1, X1, O1 to O4), and that table is the owner and gate for them. The
entries in `docs/gaps.md` that name a deferral:

| Deferral | Source | Owner and gate stated in the text |
|---|---|---|
| Rootless OCI isolation verified on a dedicated analyzer host | `docs/gaps.md` lines 5 and 33 | O2, owner role Platform/Security, depends on P3 and Q1 (`docs/status.md`) |
| Backup and restore drill on a real deployment | `docs/status.md` | O3, Platform/Backend, depends on P2 and O2 |
| S3 adapter wired into the app | `docs/gaps.md` line 8 | O4, Platform/Backend, depends on P3 |
| Scheduled reviews | `docs/gaps.md` line 155 | M1, Platform/Backend, depends on D2 |
| A third run state for a declared limitation | `docs/gaps.md` line 134 | "the backend owner"; no gate stated |
| Aligning the verification error message | `docs/gaps.md` line 32 | "D2 work"; no owner role stated |
| Five declared limits that are validated but never read | `docs/gaps.md` line 42, ADR-016 | owner and gate not stated |
| Licence gate does not read binary assets in `frontend/` | `docs/gaps.md` line 20 | owner and gate not stated; "No fix now" |
| Renaming two scripts to verb-first | `docs/gaps.md` line 37 | owner and gate not stated; "a deliberate deferral" |
| `run_manifests` and `tool_runs.config_digest` have no read endpoint | `docs/gaps.md` line 111 | owner and gate not stated |
| Gateway-to-`generate_for` helper with per-agent usage rows | `docs/gaps.md` line 130 | "D6 persisted activity"; no owner role stated |
| `runtime_endpoint` and `object_store_bucket` settings only appear in settings and env text | plan section 9, BE-04.03 | "after owner decision"; owner not stated |

Counted from the 12 rows: 4 state both an owner role and a gate (isolation, backup drill, S3, scheduled reviews); 1 states
an owner and no gate (the run-state vocabulary); 7 state no owner role (the verification message and the `generate_for`
helper name a work item only, and the five declared limits, the licence gate, the script renaming, the manifest read
endpoint and the two settings name nothing). The integration owners decide whether to fill any of the 7.
