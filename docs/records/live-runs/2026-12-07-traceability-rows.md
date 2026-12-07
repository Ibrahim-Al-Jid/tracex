<!-- docs-paths: historical — a dated record of what happened; the paths it names are the ones that existed when it was written. -->
# Milestone: the requirement rows (7 December 2026)

- Date: 2026-12-07T02:15:00Z
- Branch: `feat/tracex-traceability`
- Commit: `dabee7f` (the last of the 35 row commits; branch head `2f0b2d4`)
- Command: `python scripts/check_traceability.py`
- Exit code: 0
- Result: 35 rows, 35 requirements in the Blueprint, 0 problems

## What the rows are

One row per requirement the Blueprint declares: REQ-001 to REQ-027 from the register in `TraceX_Blueprint/01-product.md`,
and NFR-001 to NFR-008, which were a single prose line at the bottom of the page (`NFR-001/007 -> TEST-012; ...`) and are
now one row each. Each row names the module and the test file that prove it, not only a TEST id.

| Status | Rows |
|---|---|
| `proved` | 19 |
| `partial` | 9 |
| `unproven` | 7 |

The 7 `unproven` rows are REQ-012, REQ-013, REQ-015, REQ-016, REQ-017, REQ-018 and REQ-020: the Phase 3 to Phase 6
features (internal policy, Ask TraceX, notifications, patch preview, draft pull requests, live review, team roles) do not
exist in this repository. The 9 `partial` rows name what exists and what does not:

- REQ-002: create, list, rename and delete with the restore window exist; no archive state does.
- REQ-010: export, cursor pagination and the evidence explorer exist; no guidance field does.
- REQ-011: asset registration exists; OpenAPI and observation intake do not.
- REQ-014: the missing-finding state and the priority override exist; the comparison export and the PDF do not.
- REQ-019: the advisory refresh exists; scheduled reviews do not.
- REQ-021: the registry, four provider adapters and the fixture suite exist; expansion continues.
- REQ-027: the maintenance pass, health, alerts and the backup/restore smoke script exist; no restore drill has run.
- NFR-004: a manual accessibility pass exists; no automated accessibility check runs.
- NFR-008: the runbook and the smoke script exist; tested recovery targets do not.

Each of those is also one line in `docs/foundation/known-gaps.md` under "Requirements with no proof yet (7 December
2026)", appended in the first commit of the branch.

## What ran

- `python scripts/check_traceability.py` on `2f0b2d4`: 35 rows, 35 requirements, 0 problems, exit 0.
- `python -m ruff check scripts/check_traceability.py backend/tests/test_check_traceability.py`: clean.
- `python -m pytest --noconftest tests/test_check_traceability.py -q`: 13 passed. `--noconftest` because this sandbox
  has no backend install; the test imports the script by path, as `test_check_change_size.py` does.
- CI on `2f0b2d4`, read at 02:18Z: `traceability`, `backend-static`, `web`, `web-e2e`, `image-scan`,
  `migration-rollback`, `secret-scan` and `change-size` passed. The four `backend-tests` shards, `isolation`, `docker`
  and `web-e2e-real` were still running when this record was written; read the Actions run for the final state.

## What did not run

- The full backend suite here: this sandbox has no Python 3.12, PostgreSQL, Semgrep, OSV-Scanner or bubblewrap. The
  shards are the first full run of the new test file.
- No model call, here or anywhere in this work: no model-provider key exists in this environment, and nothing in these
  rows claims a run.
- The rows state what proves a requirement, not that a test passed on any particular day. The dated records are where a
  run is recorded, which is what the page now says at the top.
