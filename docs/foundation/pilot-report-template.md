# R1 pilot report (E6), template

Fill only from archived run records. Anything not measured says "not measured". No superiority claim the numbers do not carry.

## 0. Summary (5 lines max)
Question, cohort, n, headline result with interval, decision against the gates (pass / fail / inconclusive), main caveat.

## 1. What was run
Product commit, tool / rule / advisory versions, model id(s) and effective routing, prompt hashes, budget per arm (nominal and effective), seeds, repeats actually run,
run order, dates, hardware. Link to the frozen manifest and split version, and to `cases_sha256`.

## 2. Cohort
Cases by split and family, positives and clean cases, labels by weakness, label version, second-reader agreement (raw and kappa), known label gaps, ambiguous exclusions, licences.

## 3. Results by arm (holdout), n shown
| Arm | TP | FP | FN | Precision (Wilson) | Recall (Wilson) | F1 | Evidence validity | Duplicates | Abstentions | Completion |
|---|---|---|---|---|---|---|---|---|---|---|
| R / S0 / S1 / M0 / M1 / HS / HM | | | | | | | | | | |
Failure-inclusive (headline) and completion-conditional (separate row). By weakness and by family in an appendix. Per-run spread for model arms.

## 4. Paired comparisons
HM vs R, HM vs HS, HS vs R: per-repository paired difference, interval, number of discordant cases. State when n is too small to say anything.

## 5. Gate check
Each approved gate, the observed value, pass or fail. Evidence validity, scope violations, unsupported validated claims on negatives.

## 6. Cost and time
Tokens, model calls, tool calls, cost, p50 and p95 full review, time to first usable result, queue wait; cold vs warm; serial vs parallel parity (identical comparable findings).

## 7. Candidate funnel (HM)
Static observations, model-reviewed, validated additions, filtered false positives, valid findings lost in filtering, by family.

## 8. Failures and negative results
Every failed, timed out, partial or abandoned run with cause. Every missed positive in HM and every false positive, with the case and line. Hypotheses that did not hold.

## 9. Limits (always include)
Sample size and dependence; selection of the corpus; labels made with Semgrep in view before the second reader; model nondeterminism; provider changes;
training-data contamination unknown; one language and four weaknesses only; holdout read once and never used for tuning.

## 10. Hand-off
Thresholds and pilot report to owners 1 and 6 for the release manifest (A8, F7). Raw artifacts location and digest.
