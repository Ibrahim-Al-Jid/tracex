# Project status — snapshot 5 December 2026
This document is a reconstruction from the supplied source archive and its recorded checks, not a new execution result. The revised documentation does not modify runtime code.

## Foundation 0
Recorded complete as an initial engineering package. Local runtime, schema, API contracts, identity, durable jobs, storage interfaces and initial analysis exist. Dedicated host isolation and production storage/recovery remain open.

## Phase 1
| Package | Recorded implementation | Remaining engineering work |
|---|---|---|
| P2 | Accounts, projects, ZIP, purge, UI | Complete reset UI; verify full journey |
| P3 | Source index, Semgrep, OSV, internal checks, reports | Classify tool errors; preserve valid results on recoverable failure; verify process cleanup |
| P4 | BYOK, provider adapters, budgets | Verify production privacy policy; provider failure paths |
| P5 | Specialists, reviewer, persisted activity, model opt-in | Valid reviewer response and full multi-specialist run; recovery |
| G1 | GitHub App, pinned commit, ZIP parity | Retain revoked-access and private intake checks |
| Q1 | Parallel analysis, Chromium checks, CI | Complete outstanding security and isolation checks |

Recorded real source-model journey: OpenRouter development-only path, 2 calls, one static finding with one model note, AGT-002 skipped because no lockfile, AGT-003 invalid output, partial result. This establishes a real integration path, not full specialist collaboration. See [live record](foundation/live-runs/2026-12-05-first-scan-with-source-shown-nemotron.md).

Migration head recorded at 0021; local 0021→0020→0021 rollback recorded with 56 rows preserved. Prior CI results predate the documentation change. Do not assume current CI passes after removing files.

## Immediate defects
1. Semgrep partial parsing/timeouts and unavailable OSV ecosystem data may fail the entire review; distinguish recoverable coverage limitations from fatal integrity/security failures. Preserve valid observations and report incomplete coverage. ToolFailure logging may omit the tool ID.
2. Prior sandbox startup failures were associated with unreaped processes; confirm process cleanup and per-task resource limits on the actual runtime. A clean rerun is required before marking fixed.
3. Duplicate code edges were reportedly fixed before the snapshot; retain `backend/tests/test_code_index_duplicate_edges.py`.
4. Verify reviewer schema, provider errors, dependency specialist path, cancellation and budget persistence in a single integrated functional journey.
5. Complete code/config alignment with revised Blueprint: registry states, profile metadata, CI, Makefile and remaining references. These changes are not part of this docs package.

Phase 2–6 remain planned. See [roadmap](roadmap.md).
