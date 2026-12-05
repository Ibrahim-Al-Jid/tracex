# The enriched reserve (R1, split version 2)

## What it is
A second reserve, named **enriched**, to give the evaluation more positive instances than the first reserve (which has 2
instances in 767 lines). It is a separate batch: its own manifest, candidate list, labels and access log, selected with
`TRACEX_RESERVE_BATCH=enriched`. The first reserve's frozen files are untouched. No gate, threshold or holdout changed, and
no rules-only or model arm has been run on it. Its labels are AI-produced.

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

## Labels: frozen, AI-produced
Labelled on 5 Dec 2026 with the method of `reserve-labels-ai.md`: two blind readers and an adjudicator, all OpenRouter free
models from non-OpenAI, non-Anthropic, non-Google families (baidu/ernie-5.5-flash-preview, nvidia/nemotron-3-ultra-550b-a55b,
particle-ai/particle-1). The sheet had 982 lines; the readers agreed on 954, kappa 0.886 (weakness against not), and the
adjudicator decided the other 28. The labels are frozen in `reserve-enriched-labels.json` against the manifest digest and the
three inputs are in `reserve-enriched-labels/`. **No person read these repositories against the rules.**

**Result: 83 labelled lines in 40 instances** (an instance is a repository and a weakness; 44 if a file counts separately), in
37 of the 78 repositories. By weakness: WK-016 52 lines (26 instances), WK-001 22 (9), WK-015 8 (4), WK-014 1 (1).
That is far above the first reserve (4 lines, 2 instances) and above the target of about 18. It is a product of the selection
bias above and says nothing about how common the weaknesses are.

Other limits: the readers saw the source around each line and the four weakness records, never a rule or Semgrep result.
Free endpoints carry no zero-data-retention guarantee (labelling script only, not the application). The free keys hit the
daily free-model limit once; the run resumed after the reset with replies cached and no credit bought. Reader 1 repeated a
chunk after a provider error ("Input required"); the final reader files hold all 982 lines each.

## Reproduce
```
export TRACEX_RESERVE_BATCH=enriched TRACEX_EVAL_GITHUB_TOKEN=...   # tokens are never written anywhere
python -m tracex_eval.reserve discover-enriched 2021-01-01          # resumable: run again while it prints "unfinished"
python -m tracex_eval.reserve build 100 107
python -m tracex_eval.blind_sheet reserve > /tmp/sheet.csv
```
then the reader (with `--cache`), compare, adjudicate and write commands of `reserve-labels-ai.md`, all with the same env.

## Not run
Any rules-only or model arm on this reserve, any gate or threshold check, any hybrid run. Sources are fetched by `build` and are gitignored.
