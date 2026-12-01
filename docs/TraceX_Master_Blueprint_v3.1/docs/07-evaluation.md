# TraceX v3.1 — Evaluation, research and quality assurance

**Status:** proposed design baseline; all product capabilities are planned unless supported by future release evidence. **Owner:** Evaluation, research and quality assurance. [Index](../README.md).

## Research questions and hypotheses
H1: HM improves evidence-backed recall or reduces false positives versus R under agreed limits. H2: HM improves over HS in at least one family under matched resources. H3: verified cross-artifact linkage improves evidence validity versus independent analysis. H4: validation reduces unsupported claims without unacceptable recall loss. H5: caching and parallelism reduce latency without changing comparable findings. These are falsifiable hypotheses, not established research novelty.

## Related work and verification plan
Compare deterministic scanners, LLM vulnerability detection and repository-level hybrid approaches on evidence provenance, supported inputs, validation, cost, scope and reproducibility. Review Semgrep, CodeQL, OWASP Benchmark, NIST SARD and research candidates PrimeVul, ReposVul, Frame. Candidate references from prior review: https://arxiv.org/abs/2508.04448 ; https://arxiv.org/abs/2601.19239 ; https://github.com/lambdasec/frame ; https://owasp.org/projects/benchmark/ ; https://samate.nist.gov/SARD/ . These are leads, not verified citations for specific results or a completed systematic review. Before claiming novelty, record paper title/authors/date, method, dataset, limitations, exact overlap, evidence and license; search scholarly indexes and repositories for cross-artifact validation and hybrid agent security analysis; compare nearest systems. A defensible candidate contribution is measurable evidence-backed cross-artifact validation with controlled specialist routing. If prior art already covers it, refine or present an engineering contribution rather than claim novelty.

## Seven mandatory comparison arms
| ID | Configuration | Available analysis |
|---|---|---|
| R | Rules and security tools only | pinned static checks and deterministic evidence |
| S0 | Single agent without tools | fixed source packet |
| S1 | Single agent with evidence tools | same packet + bounded read-only lookup |
| M0 | Multi-agent without tools | structured analysis/reviewer handoff, fixed packet |
| M1 | Multi-agent with evidence tools | same roles + bounded lookup |
| HS | Single-agent hybrid | same static results, lookup, validation and budget as HM; one general agent |
| HM | TraceX multi-agent hybrid | real product configuration, specialists and conditional reviewer |
R/HS/HM share static analyzer outputs; S1/M1 evidence tools are not equivalent to static analyzers. HM/M1 is a full-system comparison, not isolated tool effect. HS/HM isolate specialization as far as possible: same model, eligible corpus, static tools, aggregate token/time budget, validation policy and scorer. Alternate arms and ablations exist only in independent evaluation harness. HM uses ordinary product API and report builder; verify static parity for R. No unsafe authorization bypass in deployed product.

### Datasets and ground truth

1. Use representative source snapshots from the supported ecosystem, with labeled positive and clean cases, missing context, exclusions, and cases with similar evidence that should or should not deduplicate.
2. Split development and holdout by repository or case family. Freeze the holdout before tuning. Keep expected labels away from models and execution inputs. Have a second reviewer resolve ambiguous labels and accept evidence locations in advance.
3. Start with the R1 source cohort using normalized ZIP snapshots. Within R1, test GitHub and ZIP parity separately with equivalent contents and pinned analyzers. Create separate R2 cohorts for API observations and OpenAPI contracts. In R3, evaluate gray-box correlation, including verified and unverified evidence links and mixed-perspective attribution.
4. For external context, use a compatible Java or Python OWASP static cohort or a suitable NIST SARD suite when TraceX supports it. Report those results separately from the initial TypeScript/Node.js cohort. [OWASP Benchmark](https://owasp.org/projects/benchmark) · [NIST SARD](https://samate.nist.gov/SARD/test-suites/)
5. Optionally compare with CodeQL on eligible JavaScript/TypeScript snapshots, using the same matching policy for overlapping categories. Pin its query pack and report its full coverage separately. [CodeQL language support](https://codeql.github.com/docs/codeql-overview/supported-languages-and-frameworks/)

A case manifest records dataset version, ID, snapshot hash, ecosystem, split, allowed evidence locations, coverage tags, license, and expected labels. Keep adjudication records and results inside the evaluation harness.
## Release cohorts
R1: JS/TS Express/npm source and clean negatives, ZIP/GitHub parity, secret detection only if enabled. R2: OpenAPI and supplied observations separate cohorts. R3: verified/unverified links, policy contradictions, assistant citation and abstention. R4: exact-base patch, export parity, history, authorized test-repository PR and recheck. R5: authorized lab dynamic cohort, stop/expiry/scope denial. R6: scheduler reauthorization, team isolation, advisory refresh, recovery and validated expansion. Prior cohorts remain regression suites. External datasets only for supported languages and licensed use; report separately, not as evidence of unsupported stack quality.

### Execution and scoring

- Pin snapshots, tools, rules, advisory data, model identifiers, prompts, and settings. Record effective provider routing where available. Use repeated runs, balance the execution order, and report cold and warm runs separately if caching affects timing.
- Compare both matched budgets and intended production settings. Match token and time limits and apply comparable tool budgets to tool-enabled arms. Report provider errors, timeouts, and partial completion. Missing expected findings in failed or partial runs count as misses for end-to-end recall.
- Match predictions one to one to reference labels by case, acceptable evidence location, and CWE or rule mapping. Track duplicates and abstentions. Ask reviewers to adjudicate novel findings when labels are incomplete, without showing which arm produced the finding.
- Include acceptance cases for oversized artifacts, missing context, untrusted instructions inside files, provider outages, and requests for evidence outside the owned project or account.
- Verify Review Activity separately against recorded worker states. Include skipped specialists, missing evidence, retries, partial outcomes, cancelled work, page reload, and public projection filtering. Measure status freshness separately from review completion time.
- For a new tool, rule pack, or specialist, record the exact version and effective configuration and compare only the intended change on a pinned cohort. Include clean, positive, missing-evidence, scope-denial, and relevant failure cases. Test that uploaded scanner settings cannot suppress an expected result or initiate egress. Report evidence validity and new coverage together with false positives, latency, and cost. Measure by family and keep a new or untouched holdout if a prior holdout informed tuning decisions.
- Report precision, recall, F1, evidence validity, duplication, abstention, queue wait, time to first usable result, full-review p50/p95, completion rate, tokens, model calls, tool calls, and actual cost where available. Compare parallelism and caching with the serial, cache-disabled hybrid workflow from P5. Use the B2 rules-only baseline for the seven-arm evaluation. Report metrics by cohort and weakness type, with sample sizes. Estimate uncertainty from paired results by project when the sample supports it. Calculate false-positive rates only where negatives are fully labeled.
- Use four performance runs on the same frozen cohort in Q1: serial/cache-disabled, parallel/cache-disabled, serial/cache-enabled, and parallel/cache-enabled. Report cold and warm measurements separately. Vary source, lockfile, rules, effective configuration, and advisory versions independently to check cache invalidation, and verify identical comparable findings with and without reuse.
- In B3 report candidate funnels by family: static observations, model-reviewed candidates, validated additions, filtered false positives, and valid findings lost during filtering. Record failed, skipped, and abandoned tasks. Collect the information for HM through a redacted, run-keyed test artifact in the isolated evaluation environment. Retain candidate identifiers, evidence locators, and dispositions needed for offline matching. Exclude prompts, raw model output, and secret values, and keep this instrument out of the customer API and deployed product. Reuse the same model and evidence budget for the specialist-vs-general comparison.
- Keep implementation tests separate from model comparisons. Use pytest for Python adapter, output contract, and evidence fixtures. Use Vitest for frontend units, Playwright for TraceX UI flows, and OpenTelemetry for timings in the performance runs. Evaluate cross-account access, cross-origin mutation rejection, stale leases, network-denied analyzers, and upload URL reuse after finalization independently of detection quality.

Set the quality, cost, and latency thresholds on the development cohort after recording the rules-only baseline and before hybrid tuning or holdout scoring. The hybrid product should deliver a meaningful gain in evidence-backed recall or fewer false positives while staying within the agreed limits. Tune on development data. If a holdout result informs a revision, make the next release decision using an untouched reserve or replacement holdout.
## Pre-registration and metrics
Planning target: 60 positive and 60 clean source cases across at least ten case families/repositories where feasible; actual sample size and effect-size rationale frozen before holdout scoring. At least three repeated AI runs per case where budget permits, record actual count. Split by repository/family, avoid duplicate leakage and model exposure where known; document training contamination uncertainty. Independent reviewer adjudicates ambiguous labels blind to arm. One-to-one match case + accepted locus + weakness/rule mapping. Failed or partial runs count missed positives. Precision=TP/(TP+FP), recall=TP/(TP+FN), F1=2PR/(P+R); undefined denominators NA. False-positive rate only on fully labeled negatives. Evidence validity = valid cited claims / checked cited claims; also report missing citations, abstention, duplicate rate, coverage, p50/p95, queue time, throughput, tokens, actual cost, completion, scope violations and fix correctness. Compare paired project-level differences and confidence intervals when sample supports it. Report by cohort/family and failures; no fabricated results. Provisional gate: >=95% evidence validity, zero tested scope violations, no unsupported validated claims on known security negatives; freeze minimum meaningful quality improvement and maximum recall/cost/p95 degradation after development baseline before tuning/holdout. If HM fails quality threshold or HS is equally effective at lower complexity, report inconclusive or prefer simpler configuration through an ADR; do not assert superiority.

## Ablations and experiment records
Remove specialists (HS), AI candidates, conditional AI reviewer, correlation (offline scoring only), cache; compare serial/parallel with cold/warm cache separately. Keep evidence/safety enforcement in product. Log experiment_id, case/split, arm, product commit, tool/rule/advisory/prompt/model versions, seed if supported, budget, timestamps, run ID, status, outputs, matcher/scorer version, metrics and uncertainty. Store redacted artifacts and immutable manifests; never labels or customer secrets in production. Reuse untouched reserve if holdout informs tuning.

## Quality assurance register
| Test ID | Test family | Acceptance |
|---|---|---|
| TEST-001 | Identity/project UI and API | ownership, logout, mobile and keyboard paths |
| TEST-002 | Ingestion/parity | invalid archive, immutable bytes, equivalent ZIP/GitHub |
| TEST-003 | Model gateway | verified model, malformed response, canary redaction, failure fallback |
| TEST-004 | Worker and contracts | retries, fencing, cancellation, schema drift, partial reporting |
| TEST-005 | Code intelligence/capability | unresolved symbols, framework exclusions, registry references |
| TEST-006 | Evidence and risk | invalid locators, conflicting evidence, dedup, unknown CVSS and reference vectors |
| TEST-007 | API artifacts | blocked remote refs, stale observations, no implicit live request |
| TEST-008 | Cross-artifact and assistant | unverified links, citations, abstention, scope denial |
| TEST-009 | History and remediation | comparison compatibility, exact diff, revoke, single PR, merge vs fix |
| TEST-010 | Live boundary | lab scope, expiry, cancellation and deny egress |
| TEST-011 | Scheduled/team operations | trigger reauthorization, revoked members, advisory pinning |
| TEST-012 | Platform security | all SEC invariants, malicious inputs, memory and runtime isolation |
| TEST-013 | Evaluation and performance | frozen manifests, seven arms, repeated runs, cost and p95 |
| TEST-014 | Deployment/recovery | migration, restore, rollback, readiness and audit |
| TEST-015 | Frontend and exports | accessibility, routes, session expiry, generated types, report parity |
Use pytest for units/integration and canned model responses; Vitest/React Testing Library for component tests, Playwright for E2E, contract tests for generated OpenAPI and fixtures. Run isolation tests on actual selected runtime. Manual accessibility checks complement automation. Separate deterministic tests from probabilistic evaluation. Release tests link to requirements in delivery.

## Independent evaluation repository
```text
tracex-evaluation/
  datasets/  manifests/  ground-truth/  fixtures/  adapters/
  baselines/{R,S0,S1,M0,M1,HS,HM}/  ablations/  experiments/
  runners/  scoring/  results/  reports/  configs/  tests/
  README.md
```
Separate credentials, lockfiles, access and deployment; product consumes approved reports, never depends on harness. Use authorized fixtures and isolated test accounts. Limitations: incomplete ground truth, model nondeterminism, small cohorts, framework bias, tool configuration differences, cost variation and possible contamination. Report these in every study.

## Detailed experimental protocol and quality gates
Before holdout execution, freeze a protocol recording primary endpoint, family eligibility, matching tolerances, cost/time budgets, number of repeated runs, sample-size rationale and acceptance thresholds. Choose thresholds on development data and register before holdout tuning; do not invent numeric pass results. Use repository-level grouping to avoid near-duplicate leakage. Include vulnerable and clean cases, real repository cases where licensed and representative, synthetic edge cases and missing-context examples. Reviewers independently label weakness, affected scope, acceptable evidence locators and uncertainty; adjudicate disagreements before scoring and retain a versioned record.

For every case and arm, capture input snapshot digest, environment, tool/rule/knowledge versions, provider/model identifier, prompt hash, budget, seed/settings if available, elapsed time, usage, completion and safe errors. Run the frozen cohort in balanced order; cold and warm cache results are separate. Use the same eligible input set and label set for matched comparisons; distinguish full-system comparisons from component ablations. Do not feed labels or expected evidence into model prompts. The product HM arm uses normal API and deployment behavior; evaluation-only wiring remains outside production.

### Scoring details
Match predictions to labels one-to-one using case, canonical weakness mapping and approved evidence location. Resolve ambiguous ties by deterministic matching and blinded adjudication. Unmatched predictions are false positives unless independently adjudicated as valid novel findings; unmatched labels are false negatives. Freeze any revised label version and rescore all arms consistently. Duplicates remain visible in duplicate-rate metrics and must not inflate true positives. Report validated findings separately from needs-review candidates. Count expected findings missed during failures in end-to-end recall; also report conditional-on-completion results separately. Undefined denominators remain undefined rather than silently becoming zero or one.

| Measure | Definition / interpretation |
|---|---|
| Precision | TP / (TP + FP), based on declared matching policy |
| Recall | TP / (TP + FN), including failed eligible cases |
| F1 | harmonic mean of precision and recall when defined |
| Evidence validity | accepted claim-supporting evidence / evaluated evidence claims; distinguish resolvability from semantic support |
| Duplicate rate | redundant predictions / total predictions using agreed root-cause matching |
| Coverage | executed eligible checks / eligible checks; report unsupported separately |
| Completion | terminal usable completed/partial/failed/cancelled counts, separately |
| Latency | time to first usable result and total review duration, p50/p95; disclose sample size |
| Cost | actual provider charges where known plus separate infrastructure estimate; unknown not zero |
| Security | observed invariant violations and negative-test pass/fail, not a claim of universal safety |

Report micro and per-family metrics, paired differences between arms, uncertainty intervals using repository-clustered resampling where feasible, and raw sample sizes. Avoid claiming significance on tiny or dependent cohorts; disclose model nondeterminism, dataset representativeness, incomplete labels and provider changes. Record negative results and rejected hypotheses. For release evaluation, verify previous cohorts plus new capability-specific positives, negatives, missing evidence and failure cases; security invariant failure blocks release regardless of aggregate quality. Operational thresholds are frozen after foundation measurements. A research contribution requires a verified related-work comparison and empirical evidence; engineering completion alone does not establish novelty.
