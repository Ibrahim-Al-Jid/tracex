# Project status — snapshot 6 December 2026
This document is a reconstruction from the supplied source archive and its recorded checks, not a new execution result. The revised documentation does not modify runtime code.

## Foundation 0
Complete as an initial engineering package. Local runtime, schema, API contracts, identity, durable jobs, storage interfaces and initial analysis exist and are covered by the test suite. The server-dependent checks are Phase 6 work in the [roadmap](roadmap.md), inside O1: a dedicated analyzer host with rootless OCI isolation verified on it, a recovery drill against a real deployment, and the production object-store wiring.

## Phase 1
Complete apart from two outstanding proofs: a live multi-specialist run that produces a validated finding, and the GitHub App path against real GitHub. Everything below is implemented, integrated and covered by tests; what each package still owes is named.

| Package | Recorded implementation | Remaining engineering work |
|---|---|---|
| P2 | Accounts, projects, ZIP, purge, UI | None open. The reset-confirm screen and the full journey are built and covered (#207). |
| P3 | Source index, Semgrep, OSV, internal checks, reports | Tool errors are classified and Semgrep `PartialParsing` and `Timeout` keep valid results as a coverage limitation (`test_tool_error_policy.py`). A failed sandbox start is retried once and then fails closed (`test_sandbox_start_retry.py`). Open: OSV ecosystem-data gaps, and the Semgrep exit 2 on loaded CI runners (known-gaps.md). |
| P4 | BYOK, provider adapters, budgets | Provider failure paths are covered by the outage tests (`test_d4_outage.py`). The privacy decisions are recorded in ADR-019; region and hosting are Phase 6 work. |
| P5 | Specialists, reviewer, persisted activity, model opt-in | Covered offline (`test_d5_specialists.py`). Outstanding: the live multi-specialist run that produces a `validated` finding, which needs a capability promoted above `implemented` (validation-ceiling.md). |
| G1 | GitHub App, pinned commit, ZIP parity | The App client path has run against real GitHub (6 Dec 2026, 3 live tests: installation read-only and active, a pinned snapshot fetched and normalised, an unknown ref reported). Outstanding: the API intake route built on it has only been exercised offline, because that needs the app running against a database. |
| Q1 | Parallel analysis, Chromium checks, CI | The SEC-002, SEC-004 and SEC-010 gaps are closed by the tests added on 5 December. Accessibility is a manual audit; no automated check runs. |

Recorded real source-model journey: OpenRouter development-only path, 2 calls, one static finding with one model note, AGT-002 skipped because no lockfile, AGT-003 invalid output, partial result. This establishes a real integration path, not full specialist collaboration. See [live record](foundation/live-runs/2026-12-05-first-scan-with-source-shown-nemotron.md).

Migration head recorded at 0023; a local 0021→0020→0021 rollback was recorded with 56 rows preserved. CI is not recorded in this snapshot; read the Actions runs for the commit you care about.

## Immediate defects
1. Semgrep partial parsing and timeouts no longer fail the review (coverage limitation, valid results kept); unavailable OSV ecosystem data may still fail the entire review. A Semgrep exit 2 on CI runners still fails a run and its cause is unknown (see known-gaps.md and the measured rate in ci-failures/2026-12-05-semgrep-exit-2.md). `ToolFailure` carries the tool id and its log line names it.
2. A failed sandbox start is now retried once and then fails closed as `sandbox_unavailable` (Z2, `test_sandbox_start_retry.py`). Per-task resource limits on a real analyzer host are Phase 6 work.
3. Duplicate code edges are pinned by `backend/tests/test_code_index_duplicate_edges.py`.
4. The single integrated functional journey is the outstanding live multi-specialist run: reviewer schema, provider errors, dependency specialist path, cancellation and budget persistence are covered offline, not yet in one live run.
5. Code and config alignment with the revised Blueprint landed with the project cleanup (#204): registry states, profile metadata, CI and Makefile.

Phase 2–6 remain planned. See [roadmap](roadmap.md).
