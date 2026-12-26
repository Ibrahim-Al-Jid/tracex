# The Semgrep shard measurement: the pre-registered sample, counted (26 December 2026)

<!-- docs-paths: historical -->

This is the record E4 asks for. The flake was written up on 5 December with a condition attached to it, and the
condition had been counted 44 jobs in. This page counts the rest of the sample and states whether the condition held.
It does not name a cause and it does not close the gap in [known-gaps](../gaps.md): the condition was written to
decide whether the `--jobs 1` experiment stays, not to explain why Semgrep exited 2.

## The condition, as it was written

From [the flake's record](ci-failures/2026-12-05-semgrep-exit-2.md), line 156, verbatim:

> `2442a4a7`: fewer than 8 exit-2 hits in the next 300 shard jobs on pull requests and main, otherwise revert `--jobs 1`.

The same page says at line 157 that 44 of those 300 had been counted, and at line 160 that whoever counts again counts
from `2442a4a7` and keeps counting toward the same 300 rather than restarting the sample. This page does that.

## What was counted, and how

- **The job.** A shard job is a `backend-tests (1)` to `backend-tests (4)` job of the `ci` workflow. Nothing else in CI
  runs the suite that holds the Semgrep tests.
- **The window.** `2442a4a7` is "Experiment: run Semgrep with --jobs 1 to test the exit-2 flake", 5 December 2026
  22:55:51 UTC. The first shard job after it is in run 47644739654, created 6 December 2026 11:36:43 UTC. The sample
  reached 300 finished shard jobs in run 51920102626, created 26 December 2026 08:12:03 UTC.
- **The runs.** Every workflow run created in that window whose event is `pull_request`, or `push` to `main`, which is
  the population the condition names. 76 of them produced shard jobs; the rest were runs whose `changes` job skipped the
  backend path, or runs superseded before their shards started.
- **A hit.** A failed shard job whose log carries Semgrep's exit code 2, which is how the earlier record identified
  one: the runner's facts line for the failing tool, or the job's own `Process completed with exit code 2`. Each failure
  in the sample was read from its log; the exit code quoted below is the job's own last line.

## The numbers

| Measure | Count |
| --- | --- |
| Shard jobs in the sample | 304 |
| Finished when the 300th was reached | 303 |
| `success` | 174 |
| `failure` | 8 |
| `cancelled` | 121 |
| **Exit-2 hits** | **0** |

The eight failures are two runs, all four shards of each, and every one of them ended with
`Process completed with exit code 1`:

| Run | Created | Shards | Exit |
| --- | --- | --- | --- |
| 51808217816 | 25 December 2026 15:36:51 UTC | `backend-tests (1)`, `(2)`, `(3)`, `(4)` | 1 |
| 51844240841 | 25 December 2026 20:33:56 UTC | `backend-tests (1)`, `(2)`, `(3)`, `(4)` | 1 |

The first of the two failed on a real assertion (`ValueError: ('GET', '/v1/projects/{project_id}/artifact-links') is not
in list`, the authorization matrix drift check). Neither is a tool run, and neither carries an exit 2.

## The verdict

**The condition held.** 0 exit-2 hits against a ceiling of fewer than 8, over the 300 shard jobs the condition named.
`--jobs 1` stays, and nothing is reverted.

One qualification belongs in the same paragraph as the verdict rather than under it. 121 of the 303 finished shard jobs
are `cancelled`: a newer push to the same pull request superseded the run before its shards reached the tests, because
`ci.yml` sets `cancel-in-progress` per pull request. A cancelled job never dispatched Semgrep, so it cannot carry a hit,
and counting it neither hides a hit nor makes one. On the stricter reading, the jobs that reached a verdict are 182 of
the 300, and the sample is 118 jobs short. The condition is written in terms of shard jobs, and this record counts what
it says; a reader who counts only jobs that ran should treat the sample as unfinished rather than as a pass.

What this does not establish: why Semgrep exited 2 before `2442a4a7`, and whether 0 in 182 is different from 20 in 368
by anything other than chance. The gap entry stays open on that question.

## Sources

- The condition and the earlier count: [ci-failures/2026-12-05-semgrep-exit-2.md](ci-failures/2026-12-05-semgrep-exit-2.md),
  lines 156 to 162.
- The runs: the `ci` workflow's runs for `Ibrahim-Al-Jid/tracex`, created from 2026-12-05T22:55:51Z, filtered to
  `pull_request` and to `push` on `main`. The first shard job of the sample is in run 47644739654; the last run counted
  is 51920102626.
- The exit codes: the log of each of the eight failed shard jobs, whose job ids are 160167297699, 160167297703,
  160167297715, 160167297903 (run 51808217816) and 160282529852, 160282529877, 160282529906, 160282529936 (run
  51844240841).
