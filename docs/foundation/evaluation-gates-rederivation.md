# R1.4 gates: what they require on the committed holdout (analysis, no gate changed)

Status: analysis for owner 5 and the tech lead. `thresholds.json` is not edited by this change. Method: `evaluation/tracex_eval/gates.py`
(applies the gates) and the arithmetic below, which anyone can redo with the Wilson formula already in `express_corpus.py`.

## Holdout as committed (split version 1)
24 cases. 14 have no label (negatives), 10 have exactly one label each: WK-001 2, WK-015 5, WK-016 3, WK-014 0.
Rules-only baseline on it: 6 of 10 found (WK-001 1/2, WK-015 3/5, WK-016 2/3), 0 false positives.

## What each gate needs
- Precision, Wilson 95% lower bound >= 0.7. With 0 false positives that needs at least 9 correct findings. With 1 false positive,
  14. With 2, 19. (Lower bound for n findings, all correct: 3 -> 0.44, 6 -> 0.61, 7 -> 0.65, 9 -> 0.70, 15 -> 0.80.)
- Read per weakness, no weakness can reach it: the largest holdout group is 5 labels, lower bound 0.57. `gates.py` therefore applies
  it to pooled findings and says so.
- Pooled recall gain >= 0.10 over baseline: 7 of 10 or more.
- Together on this holdout: the hybrid must find 9 of 10 with no false positive. If its true recall were 0.8 the chance of that on
  10 labels is about 0.38; at 0.9 about 0.74.
- The rules-only baseline itself fails the precision gate here (6 findings, lower bound 0.61). That is a property of the sample size,
  not of the rules.
- Zero false positives per weakness is a strict gate for a model-assisted arm, and one wrong finding fails the whole run. It is only
  fair if the negatives are plentiful and fully labelled (14 clean holdout cases is few).

## Against the Blueprint
`TraceX_Blueprint/07-evaluation.md` sets a planning target of 60 positive and 60 clean cases from at least ten repositories or
families, a frozen sample-size rationale before holdout scoring, paired and repository-clustered intervals, an independent blind
reviewer, and failed runs counted as misses. The corpus has 44 labels and 10 positive holdout cases. The Blueprint's provisional
gate also names evidence validity >= 95% and zero scope violations; `thresholds.json` has neither.

## Options (a decision for owner 5 with the tech lead, before any hybrid run)
1. Keep the gates, state "pooled", and accept that only a 9-of-10 hybrid passes. Cheap, but a pass or a fail says little.
2. Grow the holdout before the gate: label more repositories blind to Semgrep (the blind sheet in the second-reader protocol is
   the tool for it). At 20 labels with baseline recall 0.6 the hybrid needs 14 correct; at 30 labels, 21.
3. Replace the hard zero with a rate: precision lower bound >= 0.7 pooled plus a cap on false positives per 100 clean cases, and
   report per-weakness rates without gating them.
4. For recall use a paired comparison on the baseline's misses: with 4 baseline misses the hybrid must recover all 4 (exact one-sided
   sign test, p = 0.0625); reporting the gain with its interval rather than a 0.10 point cut.
Recommendation: 2 plus 3, approved in writing by the owner before the first hybrid run. Nothing here may be changed after a hybrid
result on the holdout has been read.
