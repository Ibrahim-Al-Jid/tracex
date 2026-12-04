# Evaluation protocol (R1.4)

Covers the Express configuration corpus (`evaluation/datasets/express-config-corpus`) and the OpenSSF subset. Both already
existed with a rules-only run; R1.4 adds the frozen split, the per-half baseline, the adjudication protocol and the
threshold gates.

## Datasets and licences
- Express configuration corpus: 88 public repositories pinned to full commit shas. Licences recorded per case in
  `cases.json`: MIT 74, Apache-2.0 11, ISC 2, BSD 1. Sources are downloaded, never vendored.
- OpenSSF CVE Benchmark: metadata vendored under MIT (`datasets/ossf-cve-benchmark/LICENSE`), sources not vendored.
  It labels none of the four configuration weaknesses, so it cannot measure them (ADR-020).

## Frozen split
`split.json` assigns every case to `development` (64) or `holdout` (24). The rule is in `tracex_eval/split.py`: group cases
by the weaknesses they are labelled with, order each group by a salted hash of the case id, send the first 30 percent of
each group of two or more to the holdout. It reads labels and ids only, never a scan result. `cases_sha256` ties the split
to the committed labels: a changed label fails the tests and needs a new split version, not an edit.
Rules of use: development may be read and tuned on. The holdout is scored once per frozen configuration and never informs
a rule change, prompt or threshold.

Limits, stated plainly:
- The labels were made with Semgrep output in view (`PROVENANCE.md`), and the rules were read against the whole corpus
  before this split existed. The holdout is therefore blind from now on, not for the past. A hybrid result on it is a fair
  test of the hybrid, not of the original rules.
- WK-014 has two labels and both fell in development: no holdout label, so no holdout claim about WK-014.
- Holdout counts are small (WK-001 2, WK-015 5, WK-016 3). Intervals are wide and are printed with every rate.

## Rules-only baseline (Semgrep 1.187.0, TraceX rules, no model)
Re-aggregated from the archived whole-run report, nothing re-run. Archive: `reports/express-config-baseline-by-split.json`
from `reports/express-config-corpus-semgrep-1.187.0.json`. False positives are 0 in both halves for every rule.

| Weakness | Dev labelled | Dev recall (95%) | Holdout labelled | Holdout recall (95%) |
|---|---|---|---|---|
| WK-001 | 9 | 0.889 (0.565 to 0.98) | 2 | 0.5 (0.095 to 0.905) |
| WK-014 | 2 | 1.0 (0.342 to 1.0) | 0 | not measurable |
| WK-015 | 13 | 0.769 (0.497 to 0.918) | 5 | 0.6 (0.231 to 0.882) |
| WK-016 | 10 | 0.9 (0.596 to 0.982) | 3 | 0.667 (0.208 to 0.939) |

## Adjudication protocol
1. A label is a weakness instance judged against the weakness record in `knowledge/weaknesses/`, read in context.
2. A second reader decides any case marked ambiguous; an unresolved one stays in `ambiguous` and is excluded from scoring,
   never counted as a hit or a false positive.
3. A scoring dispute is settled by changing the label with a note in the PR, which changes `cases_sha256` and so forces a new
   split version. No label changes after a holdout result is read.
4. Labels so far have one author (the corpus builder); no second reader has reviewed them. That is a known gap.

## Thresholds
`datasets/express-config-corpus/thresholds.json` holds the gates a hybrid must meet against this baseline on the holdout:
0 false positives per weakness, a pooled recall gain of at least 0.10 over the rules-only baseline, and a precision
Wilson lower bound of at least 0.7. They were written before any hybrid result existed and were approved unchanged on
2026-12-04 by the tech lead under the owner's delegation (source: the owner's voice note of that day); the file records
`approved_by` Ibrahim Hamdy and the delegation. `tracex_eval.thresholds.require_approved()` refuses a file that is not
approved and signed. WK-014 has no holdout label, so it is reported but not gated.

Reading of the precision gate (decided by Ibrahim Hamdy on 2026-12-04, delegated; the tech lead decided as an expert): the Wilson
lower bound of 0.7 is applied to the POOLED precision (all true positives over all findings on the holdout), as
`evaluation/tracex_eval/gates.py` computes it. Per-weakness bounds are reported (`precision_per_weakness_reported_not_gated`) and not
gated. The reason is arithmetic: the holdout has at most 5 findings per weakness, so no per-weakness bound can reach 0.7 (best case
about 0.57), and a per-weakness gate would fail any hybrid however good. The threshold number is not lowered: pooled, it still needs
9 correct findings with no false positive (14 with one, 19 with two). The 0-false-positives-per-weakness gate stays per weakness.
`evaluation/tests/test_gates.py` pins the reading.

## Holdout state after the 4 Dec 2026 rule fixes
The holdout is spent for WK-015 and WK-016 (three misses read there led to rule changes; `datasets/express-config-corpus/PROVENANCE.md`).
A gated hybrid run needs first: a new untouched reserve (new repositories, labels made blind by a second reader, a new split
version), a rules-only baseline recomputed on the post-fix rules, and the same thresholds. Thresholds are not lowered to fit
what the current holdout can show. This is a requirement, not work done: none of it exists.

## Not done
No hybrid (model) run exists, so no hybrid number is reported. The corpus was not re-scanned for this change.

## See also
- `docs/foundation/evaluation-gates-rederivation.md`: what the gates above need on this holdout.
- `docs/foundation/evaluation-second-reader.md`: how the single-author label gap is closed.
- `docs/foundation/pilot-design.md`, `pilot-report-template.md`, `holdout-discipline.md`: the R1.7 pilot plan and the holdout rules of use.
