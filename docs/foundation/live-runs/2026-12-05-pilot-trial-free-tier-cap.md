# Pilot trial on the free model: stopped by the daily cap (2026-12-05)

- Decision (Ibrahim Hamdy, relayed by the tech lead): nothing paid, trial on the free model, development cases only, no holdout
  result exists and the holdout stays unspent. The corpus cases are public open-source repositories at pinned commits; the
  trial sends their source to a free OpenRouter endpoint with ZDR off, which does not promise zero data retention. That was
  allowed for public code only. Never repeat it with private or unpublished code.
- Runner: `backend/tests/test_pilot_trial_live.py`; scorer: `evaluation/tools/trial_score.py`. Run by the agent, not in CI.
- Model: `nvidia/nemotron-3-ultra-550b-a55b:free` via the development no-ZDR path. No other model was tried.

## What ran

| Run | Cases | Result |
| --- | --- | --- |
| Runner, `rules` mode, no model | 4 development | 3 scanned (upload 0.46 to 0.69 MB each), 1 `no_report` (scan state failed, cause not investigated) |
| Runner, `hybrid` mode, code sharing on | 1 development (`0xnullsys__flashmind-api`) | `unmeasured`: 6 model calls, 0 charged tokens, every call `model_unavailable` |

The cause is the provider's refusal, read directly with one minimal request: HTTP 429, "Rate limit exceeded:
free-models-per-day. Add 10 credits to unlock 1000 free model requests per day", limit 50, remaining 0, reset at
2026-12-06 00:00 UTC. The 50 requests had been used by the earlier live checks of the same day and two runner starts that
hung. Nothing was retried to make the case look clean and no other free model was substituted.

## What this shows and does not show

- Detection, false-positive and cost numbers: none. The one hybrid case is unmeasured, so it is a miss for every label under
  failure-inclusive scoring, and the count of unmeasured cases is 1 of 1.
- The figure that matters for the spend decision: at 50 free requests per day, and 3 to 6 model calls per case (6 on this one),
  a free-tier day covers about 8 to 16 cases, so all 64 development cases need roughly 4 to 8 days of free-tier days, and the free model's
  invalid-response rate (1 of 2 calls in the 5 Dec scan checks) would leave a share of those unmeasured too. Any figure from
  such a run is a floor, not a measurement, and cannot stand in for a paid run. The paid price, if ever approved, is about
  $2.59 expected and $5.00 ceiling for R versus HM on the 24-case holdout (`pilot-design.md` section 14); adding 10 credits would
  also raise the free daily limit to 1000, but that is spending and was not done.
- Not confirmed: that OpenRouter has a ZDR-eligible `openai/gpt-5.4-mini` endpoint (its endpoint list shows no retention
  field). It matters the day a paid run is approved.

## Rules-only R arm over the 64 development cases (same day, no model, nothing sent anywhere)

Product static part through the API and worker (`TRACEX_TRIAL_MODE=rules`, one account per case, uploads filtered to source-like
files), scored by `trial_score.py` on the four weaknesses the corpus labels. Summary file:
`evaluation/reports/pilot-trial-rules-development-2026-12-05.json`. Run by the agent, not in CI, Semgrep 1.187.0.

- 50 of 64 cases measured, **14 unmeasured** (`no_report`, scan state `failed`). Failure-inclusive scoring counts all 14 as misses.
- Failure-inclusive, over 64 cases: WK-001 8 of 9 found, WK-014 2 of 2, WK-015 9 of 13, WK-016 9 of 10; false positives 0 on all four.
  On the 50 measured cases only: WK-015 9 of 9 (the four missed WK-015 labels are all in unmeasured cases), the rest unchanged.
  Wilson intervals are in the file and are wide (for example WK-014 has 2 labels). Development cases, labels visible, tuned on: this is a
  trial baseline, not a gate, and no holdout result exists.

### Why 14 cases failed (found, not fixed)
All 14 failed the same way: the `internal-checks` tool's sandbox did not start. Its failure detail, read for each: `bwrap: Creating new
namespace failed: Resource temporarily unavailable`, exit 1 in 3 ms. This is not the cases: cases that scanned fine earlier in the day fail
the same way when run alone now. Cause, reproduced by hand: the sandbox sets `RLIMIT_NPROC` to `analyzer_max_processes` (256, `configs/limits.json`),
and that limit counts every task of the user, zombies included. The agent's box has no init to reap orphaned `bwrap` processes (193 `bwrap` and 23
`postgres` zombies from earlier runs, 244 to 254 tasks in total), so the user is at the cap and `bwrap` fails before its first fork
(`ulimit -u 256; bwrap --unshare-user --unshare-pid true` fails with "Can't fork for pid 1" here, and without the limit it passes). Raising
`analyzer_max_processes` for the run (`TRACEX_TRIAL_MAX_PROCESSES=4096` in the runner) did not change the result, which is not understood; it
was not investigated further. The zombies cannot be removed from inside the box. So the 14 are an environment limit of this run, and a restart
of the box or a CI-style runner should clear it. It is also a product observation: the process cap is per user, not per tool run, so a worker
host where other work leaves processes behind under the same user can fail scans this way. A failed tool run does fail the whole scan
instead of degrading to the other tools (the run state is `failed`, no report). Not changed here.
Also found: scans created back to back on one account hit the product's scan quota (429 `quota_exceeded`), which is why the runner uses one account per case.
