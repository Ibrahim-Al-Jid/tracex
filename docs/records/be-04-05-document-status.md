<!-- docs-paths: historical — this record describes documents as they stood on 9 December 2026. -->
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
| `docs/architecture.md` | updated | the `intelligence/orchestration/` row and the order-of-work item said the package stays empty until a branch fills it for deletion; it holds `contracts.py`, `lead.py`, `seam.py` and `units.py`, imported by `worker/main.py`, `backend/src/tracex/engine/run.py` and `modules/reviews/recovery.py`. The rest of the page is dated design reasoning kept as written |
| `docs/status.md` | updated | one dated line added: 30 capability records, 25 `implemented` and 5 `supported`, counted from the files. Everything else is a dated snapshot that says its own date; migration head 0029 was checked against `backend/migrations/versions` (the newest file is `0029_independent_review_snapshots.py`) |
| `docs/gaps.md` | updated | the `_known_observations` line (see below). The other entries are dated and were not re-verified one by one: NOT RUN |
| `docs/requirements-traceability.md` | unchanged | `scripts/check_traceability.py` exit 0: 35 rows, 35 requirements, 0 problems, every named path exists. That proves rows and paths, not that each `proved` row is true; the proof claims were not re-run |
| `docs/adr/` (47 records and the index) | index updated, records unchanged | decisions are dated records. The index named 042 as the next number while 042 to 050 exist, so it now says 051, and two paragraphs that said the same thing about vacant numbers 006, 020 and 039 are one. Every record is in the index and no index link points at a missing file |
| developer guide: `docs/foundation/contributing-notes.md` and `README.md` (the backend folder has no README of its own) | unchanged | the test command, the 500-file and 5 MiB limits (`MAX_FILES_ADDED`, `MAX_BYTES_ADDED` in `scripts/check_change_size.py`), the `no-key-checks` make target and the two generated contract files all match the tree; bare `python -m pytest` from `backend/` collects 2373 |

`docs/gaps.md` line 135 said `_known_observations` was kept for test parity, and no test references it (see the shared
deletion register, row 6). It now says so, and notes that `analyse` has no caller either.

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

## Items carried to BE-CLEAN, 9 December 2026

Named here because no other list exists in the tree. None is changed in this stage; the first row was fixed afterwards,
in `7a4cc5f`.

| Item | Where | Disposition |
|---|---|---|
| `check_skips.py` files one credential skip under "other" because its pattern list lacks the wording | `scripts/check_skips.py`; evidence `docs/testing/skip-guards.md` and `test_the_report_and_the_gate_classify_every_reason_the_same_way` in `backend/tests/test_report_skips.py` | fixed in `7a4cc5f`: the gate asks `scripts/report_skips.py` for the class; before 22 credential / 0 tool / 1 other, after 23 / 0 / 0 |
| Duplicate: the same cancelled-run query and raise | `backend/src/tracex/engine/recovery.py:42` `require_not_cancelled` and the alias of it in the unit runner | fixed in phase 4, 9 December 2026: the engine absorbed the unit runner, which calls `require_not_cancelled` directly, so the alias is gone; phase 4 then deleted the model-unit path altogether (ADR-032 update) |
| Duplicate: `file_sha256` defined twice | `backend/src/tracex/modules/reviews/snippets.py:66` and `backend/src/tracex/deterministic/catalog.py:217` | consolidate in BE-CLEAN; crosses both lanes |
| Write-only attribute `_header_height` | `backend/src/tracex/infrastructure/render/pdf.py:705, 716, 730` | named finding, no change |
| Dataclass field `raw_state` that nothing reads | `backend/src/tracex/modules/reviews/service.py:43` | named finding, no change |
| Unused loop variable `plan_entry` | `backend/src/tracex/engine/checkpoints.py:129` | named finding, no change |

Left alone on purpose: `mtime_ns` in `backend/src/tracex/deterministic/dispatch/cache.py:64`, an `lru_cache` key argument that the
comment on the line explains. `_stop_asked` in `backend/src/tracex/engine/stages/specialist.py` and `backend/src/tracex/deterministic/dispatch/runner.py` are the async and
sync forms of one rule, not a duplicate.
