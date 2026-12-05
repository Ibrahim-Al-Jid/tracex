# The Semgrep tool-run flake: what is known, what is classified, and what is missing (5 December 2026)

This is the dated record for the open bullet in [known-gaps](../known-gaps.md) about the tool-run flake. It adds a
classification of the failure and the decision it needs. It does not name a cause: no run has been reproduced, and a
cause written from this evidence would be a guess.

## The facts, as recorded

Three CI failures on 4 December 2026 between 21:03 and 21:49 UTC, in three different shards, all in tests whose only
tool is Semgrep:

| Test | Shard | Run | Runner facts |
| --- | --- | --- | --- |
| `test_r15_reviewer_close.py::test_a_restart_after_a_resumed_reviewer...` | `backend-tests (4)` | 47423817345, attempt 1 | none in the log; `AttributeError: 'NoneType' object has no attribute 'job_id'`, so the tool's exit code is not known |
| `test_r15_last_proofs.py::test_a_real_stop_request_made_during_the_first_task_stops_the_second_task` | `backend-tests (1)` | 47431664934 | `exit_code` 2, 24,956 ms, peak RSS 12,544 KB, memory limit 8 GiB |
| `test_fixture_suite.py::test_same_snapshot_gives_the_same_report[CAP-WK-016-cors-any-origin-credentials:clean]` | `backend-tests (2)` | 47430565857 | `exit_code` 2, 23,323 ms, peak RSS 12,608 KB, same memory limit |

Common shape: exit 2 after 23 to 25 seconds, peak resident memory about 12 MB. All three re-ran green on the same code.
It has not been reproduced locally. Diagnostics (tool id, exit code, `stderr_class`, stderr tail) are logged on failure
now, which is why the next occurrence is the one that can be classified rather than the ones above.

## Classification: what the shape does and does not fit

Exit 2 is Semgrep's fatal-error exit code, so the shape says the scanner stopped rather than found something. What it
does not say is why. Each candidate below is a question the evidence can answer, not a conclusion:

| Candidate | Fits the shape? | What would confirm it |
| --- | --- | --- |
| Address-space ceiling (`analyzer_memory_bytes`, RLIMIT_AS 8 GiB) | No, on the recorded numbers: the 1 Dec failure of this kind died after about 2 s with empty stderr and was reproduced by lowering the ceiling, and this one runs 23 to 25 s with a 12 MB peak. A 12 MB peak is a process that had not yet allocated, not one that ran out. | A run with the ceiling lowered until it fails at about 24 s with the same exit code. |
| The tool's own wall clock (`analyzer_timeout_seconds`, 120 s) | No: 23 to 25 s is far inside it. | A failure at about 120 s, not 24 s. |
| Sandbox setup failure (bubblewrap or Podman refused the run) | Possible but not shown: a refused sandbox usually fails in under a second, and the recorded failures take 24 s. | The failure log's `stderr_class` naming a sandbox error. |
| A crash inside Semgrep itself (segfault or an unhandled error) | Possible. Exit 2 with a small peak is consistent with a scanner that died early in its own start-up or rule loading. | The stderr tail on the next occurrence, and whether the same fixture fails twice. |
| A race in the run's own state machine (stop requested while a tool runs, claim lost) | Possible for the first failure, which raised `AttributeError: 'NoneType' object has no attribute 'job_id'` rather than a tool error. Two states that used to depend on that race are defined now (an interrupted tool is cancelled; a claim of `None` is a `StaleLease`), which changes what a recurrence looks like, not whether it happens. | A recurrence of that `AttributeError`, which should now be impossible. |

Nothing in this table is a diagnosis. The honest statement is the one in known-gaps: the shape is recorded, the cause is
not, and the missing fact is a reproduction of exit 2 at about 24 s with a small peak and the tool's stderr.

## What the product does today, and the decision it needs

A tool that fails ends the review: the run is `failed`, the static results that did complete are kept, and no report is
published. That is the fail-closed behaviour SEC-010 asks for, and it means a flake costs a whole review rather than a
part of one.

The alternative is to classify a tool failure as **recoverable partial coverage**: keep the observations the tool did
produce, mark the coverage as incomplete with the reason, and report what was reviewed. That is a change to review-run
semantics and to what the status route tells a customer, so it is Ibrahim's call, not a fix to make while chasing a
flake.

- If he wants it, the change is: a tool failure becomes a coverage limitation with a reason code, the run completes with
  partial coverage, and a test pins exit 2 from a real tool to that outcome.
- If he does not, the behaviour stays fail-closed and the test to add is the opposite one: exit 2 from a real tool fails
  the run with the reason code it has today, which pins the current behaviour so a later change cannot quietly soften it.

Either test needs a real Semgrep process to exit 2 on purpose, which is cheap (a wrapper that exits 2) and does not need
a live model or a live host. It is not written yet because it would pin a behaviour that is still his to choose.

## What would close this

1. A reproduction: exit 2, about 24 s, small peak, with the failure log's tool id and `stderr_class`.
2. Ibrahim's decision on recoverable partial coverage.
3. The test that pins whichever behaviour he chooses.

Until all three exist this stays open, and the CI job is treated as flaky rather than green.
