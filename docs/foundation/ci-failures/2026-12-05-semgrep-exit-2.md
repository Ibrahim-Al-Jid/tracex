# The Semgrep tool-run flake: what is known, what is classified, and what is missing (5 December 2026)

<!-- docs-paths: historical -->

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

## Measured rate and what it correlates with (added 5 December 2026, 23:50 Cairo)

Counted from the GitHub Actions job logs of every `ci` workflow run created in the 26 hours before this was written
(264 workflow runs, 804 `backend-tests` shard jobs, 4 December 19:58 UTC to 5 December 21:46 UTC, every attempt
counted, reruns included). A job counts as a hit when its log has
`tool failed: tool=semgrep status=failed facts={'exit_code': 2`. Method: a script over the Actions API, run once; it is
not committed, so this table is a record of one count, not a tool anyone can rerun from the repository.

**The count is only valid from the moment the failure facts were logged.** The exit code became a logged number in
`c1468481` (5 December, 10:49 UTC). Before that a failed job carries no `exit_code` line, so the pattern finds none
there, and zero before 11:00 UTC means "not measurable", not "did not happen". The three 4 December failures above are
proof that it happened earlier. Everything below uses the 368 shard jobs from 11:00 UTC onward.

| Measure | Result |
| --- | --- |
| Shard jobs since 11:00 UTC | 368 |
| Exit-2 hits | 20 (5.4% of shard jobs) |
| Hits on a first attempt | 20 of 20 (none was on a rerun; whether each rerun then passed was not counted) |
| Other failed shard jobs, any cause, since 11:00 UTC | not separated here; the count of non-exit-2 failures in the whole window is 62 and was not classified |
| Duration of the 20 hits | 228 to 317 s for the whole shard job; the tool itself failed at 17 to 25 s |
| Peak RSS of the tool in the hits I read | about 20 MB (12 MB on 4 December) |

By how many `backend-tests` jobs were running at the same moment (overlap with other jobs in the 804, a stand-in for
busy periods on shared infrastructure, not a measurement of any runner's load):

| Overlapping shard jobs | Shard jobs | Hits | Rate |
| --- | --- | --- | --- |
| 0 to 9 | 92 | 3 | 3.3% |
| 10 to 19 | 219 | 12 | 5.5% |
| 20 or more | 57 | 5 | 8.8% |

By shard, over the whole window (only the since-11:00 UTC part is measurable, so read the ratio, not the totals):
shard 4 had 8 hits, shard 1 had 6, shard 2 had 5, shard 3 had 1.

What this supports, and what it does not:

- The rate rises with overlap: 3.3%, 5.5% and 8.8% across the three buckets. This is a weaker lead than it looks: every
  shard job runs on its own GitHub-hosted virtual machine (`runs-on: ubuntu-24.04`), so overlapping jobs do not share a
  CPU or memory with each other. If the overlap matters it matters through something shared (the artifact or package
  cache, the GitHub-side infrastructure, or the time of day), which this count cannot tell apart. That is a correlation in a sample of 20 hits. The buckets are also confounded with time of
  day and with which branches were busy, so it is evidence for a hypothesis, not a cause.
- It does not point at a memory ceiling (about 20 MB peak against an 8 GiB limit) or at the 120 s tool timeout (hits
  end at 17 to 25 s). Those two stay ruled out as before.
- Shard 3 had 1 hit against 5 to 8 on the others. Shard assignment is by test file, so this may be which tests run
  Semgrep first and how long they sit on it, or chance. Twenty hits do not separate them.
- At 5.4% per shard job and four shards per run, about one run in five has at least one hit (1 - 0.946^4 = 20%), which
  matches how often a rerun has been needed tonight. This is arithmetic on the rate, not a separate observation.

Not changed: no timeout, limit or retry. Policy stays one rerun of the failed jobs, with the timestamp reported. What
would test the overlap hypothesis directly: run the same shard with and without other jobs competing, and log the
runner's load average at the moment a tool run fails. Neither is done.

## The `--jobs 1` measurement (added 6 December 2026, 02:50 Cairo)

`2442a4a7` ("Experiment: run Semgrep with --jobs 1 to test the exit-2 flake", 5 December 22:55:51 UTC) made every
Semgrep run single-threaded, to test whether the exit-2 flake was Semgrep's own parallelism. This counts what happened
after it.

Method: the GitHub Actions API for this repository, every `ci` workflow run created at or after `2026-12-05T22:55:51Z`
up to `2026-12-06T00:42:40Z` (the newest run at the time of counting), every `backend-tests` shard job of every
attempt, and the job log of every failed shard job searched for `exit_code': 2`. The same pattern as the earlier count,
so the two are comparable. The script is not committed, so this is a record of one count, not a tool to rerun.

| Measure | Before `2442a4a7` (5 December, from 11:00 UTC) | After `2442a4a7` (5 December 22:55 to 6 December 00:42 UTC) |
| --- | --- | --- |
| Workflow runs | 264 | 11 |
| `backend-tests` shard jobs | 368 | 44 (25 success, 3 failure, 12 cancelled, 4 still running) |
| Exit-2 hits | 20 | **0** |
| Rate per shard job | 5.4% | 0% |

**The flake did not recur in the measured window, and that is not the same as fixed.** The sample is small: 44 shard
jobs against 368 before. At the earlier rate of 5.4%, about 2.4 hits would have been expected in 44 jobs, and seeing
none has a probability of about 9% - unusual, but not a result that rules the flake out. The 95% upper bound on the
rate from 0 hits in 44 jobs is about 6.8% (the rule of three), which is above the 5.4% measured before the change. So
this count supports "it has not happened since", not "single-threaded Semgrep removed it".

Two more facts from this count, for whoever picks it up:

- The 3 failed shard jobs in the window are not exit-2 hits: none of their logs carries the Semgrep failure line, so
  they failed for other reasons.
- The last exit-2 hits before the change carry the full facts line, which is what a future diagnosis needs:
  `{'exit_code': 2, 'elapsed_ms': 27923, 'peak_rss_kb': 20112, 'uid_tasks': 47, 'stderr_class': 12,
  'core_exit_after_len': 6, 'core_exit_after_class': 1, 'memory_limit': 8589934592}` with `words={}` (run 47575062467,
  shard 3, 5 December 22:07 UTC). The tool dies at 15 to 28 seconds with about 20 MB peak, well inside the 120 s tool
  timeout and the 8 GiB ceiling, and Semgrep's own stderr is reduced to a class number before it is stored, so the
  cause is not readable from CI. `--jobs 1` was followed by no recurrence in this window, so Semgrep's internal
  parallelism is a plausible contributor; it is not proven to be the cause.

**The experiment has a pass condition and has not met it.** It was stated before the run, in the CHANGELOG entry for
`2442a4a7`: fewer than 8 exit-2 hits in the next 300 shard jobs on pull requests and main, otherwise revert `--jobs 1`.
44 of those 300 shard jobs have been counted, about 15 percent of the sample, so the condition is neither met nor
failed: 0 hits is consistent with both a fixed flake and the 5.4% rate it is being compared against. `--jobs 1` is
still shipped in `tool-definitions/semgrep.json`. Whoever counts again should count from `2442a4a7` and keep counting
shard jobs toward the same 300, not restart the sample.

What would close this: the remaining single-threaded shard jobs that make up the 300, so the pass condition can be
evaluated, or a local reproduction that keeps the tool's raw stderr.
