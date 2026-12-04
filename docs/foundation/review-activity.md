# Persisted review activity and partial recovery (D6)

D6 builds the R1.5 recovery half of the review pipeline: committed checkpoints, resumable activity,
a static fallback when a specialist is unavailable, and a partial report whose coverage says exactly
what ran. ADR-032 is the decision record; this page is the behaviour and how it is verified.
TRX-05 (persisted stages, agent names and states, stable across reload), TRX-18 (a failed task
leaves the static findings standing) and TRX-04 (no key material anywhere the work touches) are the
done conditions.

## What a run now records

**The static-analysis unit commits once** (`modules/reviews/pipeline.py` `_commit_tool_results`).
Tool runs, publishable observations and the unit's checkpoint land in one fenced transaction. A
crash either leaves the whole unit committed or leaves nothing. The checkpoint's payload carries the
scanned-path set, the one product of the tool runs that has no table of its own and that coverage
needs on resume.

**Checkpoints are immutable attempt records** (`modules/reviews/recovery.py`, migration 0015).
`run_checkpoints` gains a `payload` column and the immutability trigger every immutable table
carries, with the same purge exception. A resuming attempt verifies the checkpoint's digest against
the committed `tool_runs` and `observations` rows before it trusts them; a mismatch fails the run
loudly and never silently re-runs the tools.

**Activity is persisted per attempt** (migration 0015). `agent_runs` gains `unit_id` and `attempt`
(the `reason` column came earlier, with migration 0014 and D5). Migration 0016 adds the CHECK that an agent row always names its unit. A unique partial index on `(run_id, unit_id, attempt)` makes a retried unit append a new
attempt instead of rewriting the old one. An attempt row left open by a dead worker is closed as
`internal_error` inside the next attempt's fenced transaction, so no unit says "running" for ever.
The status route projects these rows into an `activity` block (unit, label, state, reason code,
message, attempts), so the persisted agent names and states survive a reload (TRX-05). Messages come
from the gateway's fixed table, never from provider text (TRX-04).

**Model units run through an injected seam** (`intelligence/orchestration/units.py`). A `ModelUnit`
carries a stable key, a profile version label, the plan's required/optional flag and an `execute`
callable that runs one logical request through the model gateway with the shared review budget and
the attempt's usage sink. Which specialists exist and how the planner chooses them is D5's decision
and is not invented here. The running app does supply the seam now (ADR-037): scan creation pins the
account's ready connection and the worker builds one per run, so a scan with a usable connection
dispatches model units through the path above.

**The budget survives a crash.** Before the first dispatch of an attempt, the shared review budget
is restored from the run's durable `model_usage` rows (one row per dispatched call, written by the
gateway's usage sink outside the unit's commit transaction), so a resumed attempt cannot spend again
what a crashed attempt already charged.

**Failure handling keeps the static findings standing** (TRX-18). A gateway outage code
(`unavailable`, `timeout`, `rate_limited`, `deadline_exceeded`, per the D4 contract) attaches the
marked static fallback; any other answer is definitive and fails the unit without a fallback; a
local fault fails the run loudly instead of publishing a partial report that hides a bug. A run with
a failed or budget-limited unit still publishes: the report is marked partial, its coverage lists
each unit as `executed`, `failed` or `budget_limited` with the fixed reason message, and a
`fallbacks` block (present only when a fallback exists) names the unit, the reason, the message and
the charged usage. All additions to `report-1` are additive; no existing field changed.

## Tests

`backend/tests/test_d6_recovery.py` (16 tests). The unit tests run against a snapshot with no
supported source, so no tool runs and no sandbox is needed: completed/outage/definitive/
budget-exceeded outcomes, a committed unit never re-dispatched on resume, a crash mid-unit
re-dispatched with the same request id and a new attempt, a cancel during a unit, a local fault, the
status projection, budget restore semantics and checkpoint immutability with its purge exception.
Three tests run the real Semgrep toolchain: a reclaimed run resumes from the committed unit without
re-running the tools, a resumed run publishes exactly what a fresh run publishes (per-run ids
excluded), and a checkpoint whose committed rows changed fails loudly.

The mutation table below was run on this branch, one mutation at a time, by removing the behaviour,
running `test_d6_recovery.py`, and restoring the file; the count is the tests that failed in that
run (each row names the killing test).

| Behaviour removed | Tests that fail |
| --- | --- |
| the budget restore before an attempt's first dispatch | 1: `test_a_resumed_attempt_cannot_respend_what_a_crashed_attempt_charged` |
| the checkpoint immutability trigger (migration 0015) | 1: `test_checkpoints_are_immutable_attempt_records` |
| the static fallback attached to an outage answer | 1: `test_an_outage_falls_back_the_static_results_stand_and_coverage_says_what_ran` |
| a fallback attached to a definitive (non-outage) failure | 1: `test_a_definitive_failure_records_the_unit_without_a_fallback` |
| `budget_exceeded` recorded as plain `failed` instead of `budget_limited` | 1: `test_an_exhausted_budget_records_budget_limited_coverage` |
| the stale open attempt not closed as `internal_error` | 1: `test_a_crash_mid_unit_redispatches_with_the_same_request_id_and_a_new_attempt` |
| the cancel check before a unit's outcome commits | 1: `test_a_cancel_during_a_unit_ends_the_run_cancelled_with_no_report` |
| the committed-checkpoint lookup on resume (units re-dispatched) | 1: `test_a_committed_unit_is_never_re_dispatched_on_resume` |

Not yet covered by a mutation kill: the digest verification on the static-analysis checkpoint
(`test_a_checkpoint_whose_committed_rows_changed_fails_loudly` covers the behaviour but needs the
real toolchain, so it runs only where Semgrep and bubblewrap are available).

## Seams recorded, not invented

- The evidence model from R1.2 exists and is unchanged. The specialist corpus and thresholds from
  R1.4 do not exist in this repository; the `ModelUnit` seam is where they plug in, and
  `known-gaps.md` records it.
- `ModelUnit.execute` receives the shared budget, the stable request id and the attempt's usage
  sink; the gateway wiring behind it (adapters, connection selection) is D5's.
- The budget restore assumes `model_usage` rows reconcile with what the budget charged (one row per
  dispatched call, the usage sink's own contract). A write path that skips the sink would undercount
  a resumed attempt's spend; today the sink is wired in `run_model_unit` and there is no other
  caller.
