# The untouched reserve (R1.4, split version 2)

## Why
The holdout of split version 1 (24 cases) is spent for WK-015 and WK-016: the rule fixes of 4 Dec 2026 were chosen after reading
nine misses, three of them holdout cases (`evaluation/datasets/express-config-corpus/PROVENANCE.md`, `holdout-spent.json`).
Rule 3 of `holdout-discipline.md` says the next decision then needs an untouched reserve. The thresholds do not change
(`thresholds.json`, approved 2026-12-04). Not changed either: `cases.json`, `split.json`, the frozen baseline.

## What exists now
- `reserve-candidates.json`: 600 MIT-licensed JavaScript and TypeScript repositories from GitHub repository search on 4 Dec 2026
  (express, not a fork, not archived, under 30 MB, pushed after 2025-01-01). The Apache-2.0, ISC and BSD passes were stopped by the
  unauthenticated search limit, so the reserve is MIT only. Say so in any report.
- `reserve-candidates-more.json` (4 Dec 2026): 1,015 more candidates found with the same query and an authenticated search (Ibrahim's GitHub
  token, search only, set through `TRACEX_EVAL_GITHUB_TOKEN`, never written anywhere): Apache-2.0 499, ISC 394, BSD 122. They
  share no repository with `reserve-candidates.json`. They are not pinned, not checked for an `express` dependency and not labelled,
  and the manifest was not built from them: it stays reproducible from the 600 MIT candidates. The unauthenticated search limit is
  no longer what blocks growth (see below).
- `reserve-manifest.json`: 100 repositories, each pinned to a full commit, with a tree digest. They are the first 100 in a salted
  hash order (`reserve.py`) of the candidates not already in `cases.json` whose tree has an `express` dependency and at least one
  line a text search for the four weaknesses lists (767 lines in all). 250 were considered. It holds no label and no Semgrep
  result; nothing was run on these sources.
- `blind_sheet.py reserve`: the 767 candidate lines for a reader.
- `reserve_labels.py`: two blind readers, adjudication of every disagreement, freeze against the manifest digest.
- `reserve-labels.json` (4 Dec 2026): the reserve labelled and frozen. The manifest status is now `labelled` (it said `unlabelled` after the labels were frozen); the labels were re-frozen from the same three committed reader files, and only the manifest digest in them changed. The two readers and the adjudicator were AI models, not
  people: `baidu/ernie-5.5-flash-preview`, `nvidia/nemotron-3-ultra-550b-a55b` and `particle-ai/particle-1`, none of them from
  the OpenAI, Anthropic or Google families the arms will come from. 752 of 767 lines agreed (kappa 0.466 on weakness-versus-not),
  15 lines adjudicated, and the result is 4 labelled lines in 2 of the 100 repositories (2 distinct instances: one WK-016 options
  object on three lines, one WK-015 call). `docs/foundation/reserve-labels-ai.md` holds the models, the prompt, the dates, the
  agreement and the limits.
  `arm_results.py`: one scorer for the rules-only arm and any model arm. `gates.evaluate_half("reserve", ...)`: every weakness gated.
- Baseline for the old halves: `reports/express-config-baseline-by-split-after-r1-2-fixes.json`. The baseline for the reserve is
  made by the same rules after the labels are frozen, not before: a reader who has seen rule output is no longer blind to it.

## How many positives the reserve needs
The gates are: no false positive per weakness; pooled recall at least 0.1 above the rules-only baseline; Wilson 95 percent lower
bound of pooled precision at least 0.7. With no false positive the bound reaches 0.7 at 9 correct findings. With one false
positive it needs 14 correct of 15 findings. A reserve with fewer than about 18 positive labels cannot show a gain of 0.1 and clear
the bound with any margin. The reserve is built to find them but cannot promise it: the text search gives 767 lines, and how many
are weaknesses is known only after labelling. **Measured: 4 labelled lines, 2 distinct instances**, so far below 18. No gate or threshold moves for that.

What blocks growth now is yield, not the search limit. 2 instances in 100 repositories is 2 percent. At that rate about 900 more
repositories (and about 6,900 more candidate lines to read) would give 18, and the AI readers' strictness is part of the rate: reader 2
flagged 13 lines, reader 1 flagged 4, and the adjudicator rejected all 15 disputes (`reserve-labels-ai.md`). Reading 900
repositories with free models is not something this change did or claims. What is missing, exactly:
1. The 1,015 extra candidates pinned, checked for `express` and text-searched, in a second manifest batch (the code builds one
   manifest from one candidate file; a second batch needs its own manifest and freeze, since the first is frozen against its digest).
2. Two blind readers and an adjudicator for the new lines, with the families kept apart from the arms.
3. Either the 900-repository read above, or a decision by Ibrahim to enrich the selection: choose repositories by a code search
   for the weakness patterns themselves (as the first corpus was chosen, and as the limits below already admit). That raises the
   yield a lot and widens the bias already stated, and it is a selection rule the owner should decide before it is used.
4. A person on the second-reader seat for a sample, because all three seats so far are models.

## Steps
1. Two readers who are not the people who tune rules or prompts each get the sheet (`python -m tracex_eval.blind_sheet reserve`)
   and return a reader file (format in `reserve_labels.py`). Each states that they saw no label, no Semgrep output and no other
   judgement. A person who read a rule or a finding for these repositories does not qualify.
2. `python -m tracex_eval.reserve_labels compare a.json b.json` shows agreement and the lines to adjudicate. A third person
   decides each of them; a line either reader judged and the other did not is also decided.
3. `python -m tracex_eval.reserve_labels write a.json b.json adjudication.json` writes `reserve-labels.json`. Commit it with a
   changelog entry. A later change to the manifest invalidates it.
4. Freeze the configuration (holdout-discipline rule 2). Run the rules-only arm (`arm_results rules`), then each model arm. A model
   arm runs on Zeinab's or Ibrahim's side with their free models; only its findings file comes back, and the file is checked for
   labels. No provider key is written into the repository or sent anywhere.
5. `arm_results score` for each, then `gates.evaluate_half("reserve", baseline, hybrid)`. `reserve_labels.record_run` appends the
   run to `reports/reserve-access-log.jsonl` and refuses a second run of the same configuration.

## Limits to state in every report
- The reserve is MIT only and chosen by a text search, so it over-represents projects that write these settings. Recall is against
  what a text search can list, as for the first corpus.
- Labels come from two readers and an adjudicator, and here all three are AI models: no person read these 100 repositories against the
  rules (`reserve-labels-ai.md`). Reader files are committed next to the labels.
- The rule fixes were tested on development cases, the old holdout and fixtures. The reserve is the first test of them on code
  nobody read against the rules.

## The enriched batch (5 Dec 2026)
A second reserve, `enriched`, chosen by a code search for the weakness text, is documented in `reserve-enriched.md`: 78
repositories, 982 candidate lines, 83 labelled lines in 40 instances, labelled by AI only. It is biased toward projects that
write these settings and does not replace this reserve or change any gate, threshold or holdout.
