# Phase 1.5 review passes

The instruction was to review the seven stages (D1–D7) thirty times. This is the record: what each pass looked at,
what it found, and where the finding was fixed. A pass that found nothing says so, because a log that only lists
findings cannot be told apart from a log of ten passes.

Commits are on `r1.6/model-layer-to-scan`. The work before the passes is `de1dbb3..5de4ad0`.

## What the passes were run against
- The diff of the whole branch against `7c67cd8` (975 added lines across 18 files), read file by file, and the final
  state of each changed file rather than the hunks alone.
- The suites, in parts on this host: `test_r16_worker_wiring`, `test_r16_seam`, `test_r16_connection_selection`,
  `test_r16_scan_pins_connection`, `test_r16_redaction_shapes`, `test_r16_report_model_block`, `test_model_gateway`,
  `test_model_usage`, `test_budget_shared`, `test_api_core`, `test_api_flow`, `test_r15_closeout`, `test_d4_outage`,
  `test_d5_units` (238 passed, 22 skipped between them). The suites that need Semgrep and bubblewrap
  (`test_pipeline_e2e`, `test_d5_specialists`, `test_api_flow`'s end-to-end case) skip on this host, and the passes
  treat that as an open gap rather than a pass.
- Automated checks over every changed file: byte-compilation, an AST pass for imports nothing uses, a search for
  `TODO`/`FIXME`/`print(` in added lines, a search for key-shaped strings and `text(f"…")` interpolation in added SQL.

## The passes

| # | Stage | Lens | Found |
|---|---|---|---|
| 1 | D5 | Migration 0019 read on its own: column, constraint, index, downgrade order | Nothing. The index is created before the constraint is used and dropped before the column; `RESTRICT` is the right action for a record of which connection ran a scan. |
| 2 | D7 | Migration 0020: default, nullability, behaviour of existing rows | Nothing. `DEFAULT false NOT NULL` makes every existing row false without a backfill, which is what the ADR claims. |
| 3 | D5 | Selection SQL: which statuses are excluded, ordering, account scoping, provider filter | Nothing to fix. Order is total (`verified_at`, `created_at`, `id`), so two scans in one second agree. |
| 4 | D5 | `service.create`: transaction, account lock, idempotency replay | Nothing. The pin happens inside the caller's locked transaction, and a replay never reaches it. |
| 5 | D5 | Seam construction: budget, usage scope, no key on the object | Nothing. `secret_ref` stays a reference; the sink is per agent run. |
| 6 | D3 | Gateway `usage_sink`: every write path uses it, default preserved | The sink was resolved twice (`or` in `_write_all`, again in `_write`). Simplified to one resolution (3199c4d). |
| 7 | D5 | `process_job`'s seam factory: precedence, and where the call sits | The seam was built **before** the `try`, so a failed read of the run's connection escaped into the worker's loop instead of failing the attempt with a reason. Moved inside (3199c4d). |
| 8 | D3/D4/D5 | Worker `main`: gateway parity with the API, readiness policy, one factory per process | The worker carried its own copy of the API's five gateway steps, so the two could drift. Both call `models/wiring.build_gateway` now (3199c4d). `SeamFactory` also held a `settings` nothing read; removed. |
| 9 | D4 | Report: fallbacks list, `model` block, what reaches the payload | Nothing. No key, prompt or provider text: `models` is the model names, `provider` is a name. |
| 10 | D4 | `AgentRecord.fallback` and `_agent_record` | Nothing. The agent row keeps the reason code; the fallback is a separate field, so a reason code cannot be overwritten by a fallback's. |
| 11 | D7 | Redaction: the twelve new shapes | Nothing to fix. Each is anchored on a prefix the service assigns. The JWT shape needs three segments of 8+ characters, so prose cannot match it. |
| 12 | D7 | `share_code_for_run`: read timing, default, account scope | Nothing. Read per run through the project's account, so turning it off binds the next call. |
| 13 | all | Documentation truth: every claim the change made false | Eight places still said no review calls a model, and ADR-033 said no setting stores code sharing. Fixed in 5de4ad0, with the three earlier ADRs amended rather than rewritten. |
| 14 | all | The same search again after the fix | Nothing left except `docs/releases/r1-release-manifest.md`, which was a dated release record and stays as written. That file was removed on 5 December 2026 by the phase restructure (`e32bdff2`), so the reference here is history, not a live path. |
| 15 | D3 | Budget: is a real scan's spend charged where a resume reads it | Nothing. The sink writes under the attempt's `agent_runs` row, which is what `restore` reads. |
| 16 | D3 | Budget: what happens when the usage write fails | Nothing. `_write_all` stops the budget, as before; the per-call sink did not change that. |
| 17 | D4 | Outage path: marked fallback, no charge for a refused call | Nothing. A refused connection answers `connection_not_ready` with no provider call; an outage arrives as `StaticFallback`. |
| 18 | D4 | The report's `model` block against the rows it reads | Nothing, but it was untested outside the Semgrep-gated suite. Pinned directly in 4f9c3c1. |
| 19 | D5 | A connection revoked between creation and the run | Nothing. `pinned_for_run` reads the status fresh and the gateway's readiness policy re-checks it at dispatch. |
| 20 | D5 | An account with no ready connection | Nothing. The scan is created, pins nothing, and the worker hands the pipeline `None`. |
| 21 | D5 | A connection whose key was rotated mid-scan | Nothing. The reference is re-read at dispatch, and `is_current_ready` compares the reference it now reads. |
| 22 | D6 | Resume after a crash mid-dispatch | Nothing new. The request id, the attempt and the budget restore are D6's and unchanged; the seam adds no state of its own. |
| 23 | D5 | Two workers claiming jobs for the same run | Nothing. Each claim builds its own seam from the same run row; the budget and the duplicate guard are the database's. |
| 24 | D5 | Cancellation between units | Nothing. The seam is a callable; cancellation is still observed by the pipeline, not by the seam. |
| 25 | all | Added SQL: parameterisation, no interpolation, no new statement on a hot path | Nothing. Every new statement is parameterised, and the new reads happen once per job or once per publish. |
| 26 | all | Added lines: no `TODO`, `FIXME`, debug print, or key-shaped string | Nothing. |
| 27 | all | Imports and dead code in every changed file | Nothing beyond `from __future__ import annotations`, which the AST pass flags by construction. |
| 28 | all | Naming and reason codes against the repository's conventions | Nothing. The new reason is the existing `model_not_configured`; no new public reason code was invented. |
| 29 | all | ADR-037 and the changelog against the code as it now stands | Nothing. The limits section names what is still blocked (D2). The code-sharing switch has an API route since `routes_auth.py` added `GET` and `PUT /v1/account/code-sharing`, and the live run of 6 December set it through `PUT`. |
| 30 | all | The whole diff once more, with every earlier finding in hand | Nothing new. The three code findings of passes 6–8 and the documentation finding of pass 13 are the whole list. |

## What the passes did not close
- **D2's live path was not run.** Storing and verifying a provider key needs a key the owner holds (a free-tier key is
  enough). Not touched, as instructed at the time.
- **The end-to-end path is unproven on this host.** A scan that actually dispatches a specialist through the worker
  needs Semgrep and bubblewrap; the seam is covered against the real gateway, the real budget and the real usage
  table, and the worker's wire is pinned, but the two together have not run here.
- **The code-sharing setting has no API route.** It can be changed in the database only; the scan that reads it is
  correct either way.
- **One connection per scan, no per-scan provider choice.** Recorded in ADR-037's consequences, not fixed here.
