# Seven-arm pilot design (E5), draft for owner 5

Status: draft. Grounded in `TraceX_Blueprint/07-evaluation.md` (arms, execution and scoring, pre-registration, ablations) and
`docs/roadmap.md` R1.4 to R1.7 at main 4748ac3. Nothing here is a result. Items marked DECIDE need owner 5 and the tech lead
before the first model run.

## 1. Questions
H1 HM vs R (recall or false positives under agreed limits). H2 HM vs HS (does specialisation help at matched resources). H4 validation
reduces unsupported claims without unacceptable recall loss. H5 cache and parallelism cut latency without changing findings.
H3 (cross-artifact) is R3, out of scope. Hypotheses, not claims.

## 2. Arms (Blueprint table)
| Arm | What runs | Inputs |
|---|---|---|
| R | pinned Semgrep rules and tools, no model | the corpus snapshot |
| S0 | one model, no tools | fixed source packet |
| S1 | one model, bounded read-only lookup | same packet + lookup |
| M0 | multi-agent handoff, no tools | fixed packet |
| M1 | multi-agent, bounded lookup | same roles + lookup |
| HS | one general agent with R's static results, lookup, validation | same budget as HM |
| HM | the product: specialists + conditional reviewer + validation | product API and report builder |
Controls: same model id, same eligible files (2 MiB per-file cap, D7), same source packet builder, same scorer. R, HS and HM share the
same static output (check parity: HM's static part must equal R, bit for bit, on every case). S1/M1 lookup is not a static analyzer;
report them as different kinds of evidence.
Where it runs: S0, S1, M0, M1 and HS exist only in an independent harness outside the product (Blueprint). HM goes through the
normal scan API with an opted-in model connection (#125, ADR-037) and the code-sharing setting on.
DECIDE: who builds the harness arms (owner 4 provides gateway and budgets; owner 5 owns the harness and scorer).

## 3. Matched budgets
Provisional product limits: 12 model calls and 24,000 tokens per review (D3). Matched-budget runs give every model arm the same cap
(tokens, calls, wall time, tool calls). A second, labelled "production settings" run uses each arm's intended defaults. Owner 4
supplies one fixed budget per arm. Record the effective values per run, not the nominal ones.
Upper bound on tokens at the cap: model arms 6 x cases x repeats x 24,000. Holdout only (24 cases, 3 repeats): 6 x 24 x 3 x 24k = 10.4M tokens.
Development (64 cases): 27.6M. Both at the provisional cap; real use will be lower. Needs the hosting and provider-cost decision (Hosting cost,
open in the PDF) before any run.

## 4. Repeats, order and determinism
R and the static part of HS/HM are deterministic: one run, plus a re-run to prove it (parity gate, C7). Model arms: at least 3 repeated runs per
case where budget permits, record the actual count. Balanced, randomised arm order per case with a recorded seed; cold and warm cache reported
separately. Do not average away nondeterminism: report each run and the spread.

## 5. Cohort
R1 cohort today: Express configuration corpus (88 repos, 44 labels, 24 holdout cases of which 10 positive). Blueprint planning target:
60 positive + 60 clean from >= 10 families. DECIDE: grow the corpus (second-reader work first, blind labelling for new repos) or run the
pilot on the current corpus and state the sample size and its consequence in the report. Sample size and effect-size rationale are frozen before holdout scoring.
Development is for building and tuning; holdout only at the gate (see holdout-discipline.md).

## 6. Scoring (one scorer)
One-to-one match on case + accepted locus (file, line window 3) + weakness. Use `express_corpus.score_case`, not `scoring.py` (no locus). Failure-inclusive:
a failed, timed out or partial run counts every expected label as a miss (fixed locally in the R1.4 branch; also report completion-conditional recall
separately). Unmatched predictions are false positives unless a reviewer, blind to arm, adjudicates them as valid novel findings; then labels are
versioned and every arm is rescored. Duplicates are counted (duplicate rate) and never add to true positives. Undefined ratios stay NA.
False-positive rates only on fully labelled negatives (the 48 unlabelled cases are negatives only for the four weaknesses, and only after the second reader).

## 7. Measures
Precision, recall, F1, evidence validity (valid cited claims / checked claims), missing citations, abstention, duplicate rate, coverage, p50 and p95 time,
queue wait, time to first usable result, completion rate, tokens, model and tool calls, cost, scope violations. By weakness and by family with n shown.
Uncertainty: Wilson per rate; paired difference per repository (cluster by repository) when the sample supports it; no significance claim on tiny or dependent samples.

## 8. Ablations (Blueprint)
Remove specialists (= HS), AI candidates, conditional reviewer, correlation (offline), cache; serial/parallel x cold/warm. Candidate funnel per family: static
observations, model-reviewed, validated additions, filtered false positives, valid findings lost in filtering, via the redacted run-keyed artifact (no prompts, raw output or secrets).

## 9. Run record (one row per run)
experiment_id, case, split, arm, product commit, tool/rule/advisory/prompt/model versions, seed, budget (nominal and effective), timestamps, run id, status,
outputs, matcher/scorer version, metrics. Store redacted artifacts and immutable manifests. Labels never reach prompts or product inputs.

## 10. Gates and stopping rules
Gates in `thresholds.json` apply to HM on the holdout vs R (see evaluation-gates-rederivation.md; decide the interpretation first). Blueprint provisional gate also: evidence
validity >= 95%, zero scope violations, no unsupported validated claims on known security negatives. If HM misses the gate, or HS is as good at lower complexity, report
inconclusive or prefer the simpler configuration by ADR. No superiority claim the numbers do not carry.

## 11. Prerequisites (from the repo and PDF)
R1.5 specialists exist but are reachable only via an injected seam and have never run against the corpus; no scan with a real model yet. Needs: provider key (owner),
hosting and cost approval, R1.5/R1.6 done, staging, owner 4's per-arm budgets, owner 3's frozen snapshot format and rules-only output, second-reader labels, thresholds ratified.

## 12. Order of work
1 ratify gates and cohort size. 2 harness skeleton + parity check on R and HM static. 3 dry run on 3 development cases with a fake provider (budget, logging, failure paths).
4 development runs, tune. 5 freeze configuration, manifest and rationale. 6 holdout once. 7 report.
