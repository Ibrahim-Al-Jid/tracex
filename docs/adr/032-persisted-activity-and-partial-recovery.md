# ADR-032: Persisted review activity, checkpoints and partial recovery

Status: **accepted** (2026-12-03), Phase 1.4 (D6). Checked against `backend/src/tracex/engine/recovery.py`,
`agents/units.py`, `backend/src/tracex/engine/run.py`, migration 0015 and
`tests/test_d6_recovery.py`.

## Context
Before this change a crashed scan attempt started over: nothing recorded which units had finished,
the tools ran again, and a run that lost a specialist had no way to say so. Blueprint 04 asks for
checkpoints as immutable attempt records, for attempts to resume from committed state, for a
deterministic fallback when a specialist is unavailable, and for a report whose coverage says
exactly what ran (TRX-05, TRX-18). The physical schema (migration 0001) already carried
`run_checkpoints` and `agent_runs` for this; nothing wrote or read them.

## Decision
**Checkpoints are committed, immutable attempt records** (`backend/src/tracex/engine/recovery.py`,
migration 0015). `run_checkpoints` gains a `payload` column for the small in-memory products of a
committed unit that a resuming attempt cannot recompute from tables alone (today: the set of paths
the tools reported as read, which coverage needs). Rows become immutable with the same trigger and
purge exception every immutable table carries. A resuming attempt verifies the checkpoint's digest
against the committed `tool_runs` and `observations` rows before it trusts them; a mismatch fails
the run loudly, it never silently re-runs.

**The static-analysis unit commits once.** Tool runs, publishable observations and the unit's
checkpoint land in one fenced transaction (`_commit_tool_results`). A crash either leaves the whole
unit committed (the next attempt resumes from it and the tools never run twice) or leaves nothing
(the next attempt runs the tools again). Publication reads the committed rows whether this attempt
committed them or resumed from them, so a resumed run publishes exactly what a fresh run publishes.

**Activity is persisted per attempt** (migration 0015). `agent_runs` gains `unit_id` (the stable
unit the attempt belongs to) and `attempt` (an attempt is separate from task identity, Blueprint 04). The `reason` column (a safe terminal reason code) was added earlier by migration 0014 (D5). One unique partial index on `(run_id, unit_id, attempt)`
makes a second row for the same attempt impossible: a retried unit appends a new attempt instead of
rewriting the old one. The status route projects these rows into an `activity` block (unit, attempt,
state, reason, message), so the persisted stages, agent names and states survive a reload (TRX-05).
A stale open attempt row from a crashed worker is closed as `internal_error` before a new attempt
starts, so no unit shows as running forever.

**Model units run through an injected seam** (`agents/units.py`). A `ModelUnit`
carries a key, a profile version and an execute callable; the pipeline dispatches the units it is
given through `run_model_unit`. Which specialists exist and how they are chosen is D5's decision and
is not invented here. Nothing in the running app gives the worker a model connection (scan creation
has no model selection), so in the app a scan dispatches no model units *(amended by ADR-037: scan creation pins the account's ready connection, so a scan with one dispatches units)*; units run only where the
seam is injected, today the tests. Each dispatched unit records its `agent_runs` attempts, restores
the shared review budget from the run's durable `model_usage` rows (one row per dispatched call, so
a resumed attempt cannot spend again what a crashed attempt already charged), and writes its own
checkpoint when it commits.

**Failure handling keeps static findings and says exactly what ran** (TRX-18). A gateway outage code
(`unavailable`, `timeout`, `rate_limited`, `deadline_exceeded`, per ADR-029's contract) attaches the
deterministic static fallback with the fixed operator message; any other gateway answer is
definitive and fails the unit without a fallback; a local fault fails the run loudly. A run with a
failed or budget-limited unit still publishes: the report is marked partial, its coverage lists each
unit as `executed`, `failed` or `budget_limited` with the reason, and a `fallbacks` block (present
only when a fallback exists) names the unit, the reason and the message. All additions to `report-1`
are additive; no existing field changed.

## Consequences
- `run_checkpoints` and `agent_runs` are no longer write-only schema: purge keeps them in its
  cascade, and the immutability trigger on checkpoints carries the purge exception.
- A report from a partial run still contains every deterministic finding the tools produced; only
  the specialist layer is missing, and coverage says which and why.
- Resuming trusts committed state only after the digest check; a database that lost or gained rows
  under a checkpoint is a loud failure, not a silent re-scan.
  thresholds from Phase 1.4 do not exist in this repository; nothing here invents them, and the seam is
  recorded as a gap in `docs/gaps.md`.
- **Two seams, not one.** D6's `ModelUnit` seam (`agents/units.py`) runs a whole unit that
  owns one call or a few. D5's specialists do not plug into it: they run through `SpecialistSeam`
  (`backend/src/tracex/seam.py`, used by the specialist and validation stages, ADR-031),
  which has its own per-task checkpoints (`d5:<agent>`,
  `d5:review:<fingerprint>`) and its own unit ids. An earlier version of this ADR said D5 plugs into the
  `ModelUnit` seam; that was wrong. Both seams share the review's one `ReviewBudget`, built once in
  `process_job` and restored from durable usage.
- Migration 0016 gives every D5 agent row a `unit_id` (legacy rows backfilled as `d5:legacy:<id>`) and adds the
  CHECK `agent_has_unit`, so the unique `(run_id, unit_id, attempt)` index guards them. A dead open row is closed
  as `internal_error` when its unit resumes and again at publish. The status `agents` list shows the latest attempt per unit,
  and the `activity` block excludes D5 rows (it lists D6 units).
- Restore of the budget (`pipeline._restored_budget`) adds to the `model_usage` rows: any higher figure an agent row recorded
  (a usage write that failed), one call presumed for a dead open row that has no usage row, charged at one call's
  share of the token limit (`token_limit // call_limit`, the rule the D6 unit rows already used), and the hard-stop flag.
  Charging the whole reviewer pool instead starved the reviewer for good after any reviewer crash (found by `test_r15_resume`).
  **Gap:** a crash after a repair call, for a task whose first call did write a usage row, is not detectable, so that one call is not charged again on resume.

## Decision: a stop request that breaks the reviewer loop after some reviews (Phase 1.4 close-out)

A stop (cancel) request is checked before each specialist task and before each reviewer unit. When it lands after the
reviewer has already finished some units:

- the run ends `cancelled` and **no report is published**; nothing the reviewer produced is shown to a reader;
- the reviews already committed stay committed as `d5:review:<fingerprint>` checkpoints (they are immutable and a later
  run of the same job could reuse them);
- the reviewer's `agent_runs` row is closed `cancelled`, never `completed` and never `failed`;
- the reviewer's own coverage record in the analysis is `failed` with reason `cancelled` (eligible N, reviewed M). It is
  **never `executed`**. An earlier version reported `executed` with reason `partial_review`, which says a reviewer that
  was cut short did its job. Because a cancelled run publishes no report, this record is not visible to a customer, so the
  choice only keeps the code and its tests truthful; it cannot show in a report.

Pinned by `test_stop_after_some_reviews_cancels_the_run_and_never_reports_the_reviewer_as_executed` and
`test_l4_the_reviewer_row_is_cancelled_not_completed_when_a_stop_breaks_before_any_call` (tests/test_r15_closeout.py).

## Update (2026-12-09, phase 4): the `ModelUnit` seam is removed

<!-- docs-paths: historical -->
The second seam this ADR decided on is gone. `backend/src/tracex/agents/units.py` (`ModelUnit`,
`run_model_unit`, `UnitOutcome`), its stage parameter, its per-unit coverage rows and the `fallbacks`
entries it produced were deleted, and `engine/units.py` with them.

Two facts decided it. Nothing that ran a scan ever built a model unit: the worker's attempt carries no
model unit, and only tests handed one to the driver, so the path was reachable from tests alone. And
the class was filed under the static-analysis stage while the driver ran it inside validation, so the
activity rows it wrote named a stage the work did not happen in. A path that no scan can reach and that
records the wrong stage is not a seam to keep for later; it is a second path.

This contradicts the close line of D6 as it was written, which describes a third `ModelUnit` run. That
run no longer exists. What this ADR decided that survives: checkpoints as immutable attempt records, the
digest check on resume, the resumed attempt that never re-runs committed tools, the budget restored from
durable usage (`_restored_budget`), and the partial report whose coverage and fallbacks describe the
specialist and reviewer tasks that ran. A review's model work has one path, `SpecialistSeam` (ADR-031),
and the "two seams, not one" decision above is superseded to one seam.

The D6 sections that describe the unit path (`agents/units.py`, the `ModelUnit` seam, the unit outcome
and cancel tests) describe a state this repository no longer has; they are left as written, dated, and
`docs/foundation/review-activity.md` carries the current behaviour.
