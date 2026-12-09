# Persisted review activity and partial recovery (D6)

D6 builds the Phase 1.4 recovery half of the review pipeline: committed checkpoints, resumable activity,
a static fallback when a specialist is unavailable, and a partial report whose coverage says exactly
what ran. ADR-032 is the decision record; this page is the behaviour and how it is verified.
TRX-05 (persisted stages, agent names and states, stable across reload), TRX-18 (a failed task
leaves the static findings standing) and TRX-04 (no key material anywhere the work touches) are the
done conditions.

## What a run now records

**The static-analysis unit commits once** (`backend/src/tracex/engine/run.py` `_commit_tool_results`).
Tool runs, publishable observations and the unit's checkpoint land in one fenced transaction. A
crash either leaves the whole unit committed or leaves nothing. The checkpoint's payload carries the
scanned-path set, the one product of the tool runs that has no table of its own and that coverage
needs on resume.

**Checkpoints are immutable attempt records** (`backend/src/tracex/engine/recovery.py`, migration 0015).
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

**The model-unit path was removed** (phase 4, ADR-032 update). D6 shipped a second seam,
`agents/units.py` (`ModelUnit`, `run_model_unit`, `UnitOutcome`), and nothing that ran a scan ever
used it: the worker's attempt built no model unit and handed the engine none, so only the tests
dispatched one. It also filed its activity under the static-analysis stage while the driver ran it
inside validation, so the rows it wrote named the wrong stage. A review's model work now goes through
the specialist seam only (`agents/runtime.py`, D5, ADR-037), which is the path the running app uses
and the one the report's coverage and fallbacks describe.

**The budget survives a crash.** Before the first dispatch of an attempt, the shared review budget
is restored from the run's durable `model_usage` rows (one row per dispatched call, written by the
gateway's usage sink), so a resumed attempt cannot spend again what a crashed attempt already
charged (`engine/run.py` `_restored_budget`, `agents/models/budget.py` `restore`).

**Failure handling keeps the static findings standing** (TRX-18). A gateway outage code
(`unavailable`, `timeout`, `rate_limited`, `deadline_exceeded`, per the D4 contract) attaches the
marked static fallback; any other answer is definitive and fails the unit without a fallback; a
local fault fails the run loudly instead of publishing a partial report that hides a bug. A run whose
specialist or reviewer task failed or ran out of budget still publishes: the report is marked partial,
its coverage lists each agent as `executed`, `failed` or `budget_limited` with the fixed reason
message, and a `fallbacks` block (present only when a fallback exists) names the agent, the reason,
the message and the charged usage. All additions to `report-1` are additive; no existing field
changed.

## Tests

`backend/tests/test_d6_recovery.py` (6 tests after phase 4 removed the model-unit tests with the path
they covered). Two test the budget's cross-attempt accounting against the budget itself: a restore
binds the call and token ceilings for the next attempt, and a restore is refused once the attempt has
made a request. One holds the checkpoint table immutable with its purge exception. Three run the real
Semgrep toolchain: a reclaimed run resumes from the committed unit without re-running the tools, a
resumed run publishes exactly what a fresh run publishes (per-run ids excluded), and a checkpoint
whose committed rows changed fails loudly.

What the file no longer proves, because the behaviour it proved was deleted: the unit outcomes
(completed, outage, definitive, budget-exceeded), the per-unit coverage and fallback rows, the cancel
during a unit, the status projection of a unit's attempts, and the unit resume paths. The status
projection still has a test of its own (`tests/test_r15_status_rows.py`), and the fallback and
coverage behaviour for agents is covered by `tests/test_d4_outage.py` and `tests/test_d5_specialists.py`.

The mutation table below was run when the behaviour it names was introduced, one mutation at a time,
by removing the behaviour, running the test that covers it and restoring the file. The rows for the
deleted unit path went with it; the remaining rows name tests that still exist.

| Behaviour removed | Tests that fail |
| --- | --- |
| the checkpoint immutability trigger (migration 0015) | 1: `test_checkpoints_are_immutable_attempt_records` |
| a budget restore over an attempt that already made a request | 1: `test_a_budget_can_only_be_restored_before_its_first_request` |

Not yet covered by a mutation kill: the digest verification on the static-analysis checkpoint
(`test_a_checkpoint_whose_committed_rows_changed_fails_loudly` covers the behaviour but needs the
real toolchain, so it runs only where Semgrep and bubblewrap are available), and the restore binding
the ceilings (`test_a_restored_budget_binds_the_limits_across_attempts` asserts the arithmetic of a
restore, not the call site that performs it).

## Seams recorded, not invented

- Which specialists exist, how the planner chooses them and how a review's model connection is
  selected are D5's and Phase 1.1's decisions. The running app supplies the specialist seam per run
  (ADR-037): scan creation pins the account's ready connection, and a scan dispatches model work only
  through that seam. `docs/gaps.md` records what is still open.
- The budget restore assumes `model_usage` rows reconcile with what the budget charged (one row per
  dispatched call, the usage sink's own contract). A write path that skips the sink would undercount
  a resumed attempt's spend; the sink is the gateway's, and every dispatch in the tree goes through it.
