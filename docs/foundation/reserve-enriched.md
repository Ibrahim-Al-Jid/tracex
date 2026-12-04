# The enriched reserve (R1, split version 2)

## What it is
A second reserve, named **enriched**, to give the evaluation more positive instances than the first reserve (which has 2
instances in 767 lines). It is a separate batch: its own manifest, candidate list, labels and access log, selected with
`TRACEX_RESERVE_BATCH=enriched`. The first reserve's frozen files are untouched. No gate, threshold or holdout changed, and
no rules-only or model arm has been run on it.

## Selection bias, stated plainly
The first reserve was picked by a repository search that never looked at code. The enriched one was picked by a GitHub
**code search for the weakness text itself** (`secure: false`, `httpOnly: false`, an `errorhandler` call, `credentials: true`
with `origin: true`). It therefore over-represents projects that write these settings. Any rate measured on it (positives per
repository, precision, recall) is not a rate for Express projects in general. It is useful to find out whether a rule or a
model catches real instances, and not to estimate how common they are. It also does not stand in for the first reserve.

## How it was chosen
1. Code search (8 queries: four weaknesses, JavaScript and TypeScript, 3 pages of 100): 2,197 distinct repositories.
2. Repositories ordered by a salted hash of the name (`tracex-express-reserve-v2-enriched:`), outcome-blind. The first 600
   were looked up (cost cap).
3. Kept 107: licence mapped to a proper SPDX id (MIT, Apache-2.0, ISC, BSD-2-Clause, BSD-3-Clause; BSD is no longer collapsed),
   not a fork, not archived, under 30 MB, pushed after 2021-01-01.
4. Dropped repositories already in `cases.json` or in the first reserve. Pinned at the head commit with a tree digest. Kept
   those with an `express` dependency and at least one text-search line: **78 repositories** (MIT 68, Apache-2.0 8,
   BSD-3-Clause 2), **982 candidate lines** in 372 files (cookie/session 339, errorhandler 335, cors 308).
No Semgrep or other rule ran before the labels, and none has run since.

## Labelling status: NOT labelled yet
The manifest status is `unlabelled` and there is no `reserve-enriched-labels.json`. Labelling uses the method of
`reserve-labels-ai.md` (two blind readers and an adjudicator from OpenRouter free models: baidu/ernie-5.5-flash-preview,
nvidia/nemotron-3-ultra-550b-a55b, particle-ai/particle-1). On 5 Dec 2026 both free keys hit OpenRouter's free-model daily
limit (50 requests a day without credit). Reader 1 finished 8 of 14 chunks and reader 2 3 of 14 before the limit; the replies
are cached outside the repository and are not committed. No credit was bought. Labelling resumes after the daily reset and the
labels are frozen with `reserve_labels write` in a later commit. Until then nothing here is a label.

## Reproduce
```
export TRACEX_RESERVE_BATCH=enriched TRACEX_EVAL_GITHUB_TOKEN=...   # tokens are never written anywhere
python -m tracex_eval.reserve discover-enriched 2021-01-01          # resumable: run again while it prints "unfinished"
python -m tracex_eval.reserve build 100 107
python -m tracex_eval.blind_sheet reserve > /tmp/sheet.csv
```
then the reader, compare, adjudicate and write commands of `reserve-labels-ai.md`.

## Not run
The labelling, any arm, any gate. Sources are fetched by `build` and are gitignored.
