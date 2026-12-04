# ADR-039: Corpus feasibility for R1.4 (task E4)

Status: **accepted** (2026-12-04) by Ibrahim Hamdy, delegated; the tech lead decided as an expert. Not a feasibility claim for any weakness class.

## Context
The foundation scan of the OpenSSF CVE Benchmark produced 0 findings and covered none of the weakness classes the rules claim
(ADR-020; first 40 of 223 cases scanned). The benchmark labels no CWE-614, CWE-1004, CWE-215 or CWE-942 case, so it cannot
measure the `configuration` pack. The Express configuration corpus (88 pinned repositories, 44 labels) was added instead.
The roadmap does not record which of the three E4 options was chosen.

## Decision
Change the cohort for R1: the Express configuration corpus is the R1 evaluation cohort for the rules-only baseline and the pilot.
The OpenSSF benchmark stays as a harness check and as a record of an accepted gap. Rules for its classes are not written in R1.
This follows the framework-scope recommendation (Express only in R1; no coverage claim without coverage).

## Accepted gaps (recorded, not hidden)
- No R1 evidence about injection or other classes in the OpenSSF set; nothing is reported as a feasibility result for them.
- The cohort covers four configuration weaknesses, 44 labels, mostly small example and student projects selected by code search
  for the same patterns. It does not represent Express code in general.
- Labels have one author and were made with Semgrep output in view; see the second-reader protocol.
- A judgement-heavy cohort, where a model could add value beyond rules, does not exist yet. Until it does, the pilot measures
  the hybrid on a narrow slice and must say so.

## Consequences
The pilot (E5, E6) is scoped to this cohort. Growing it (more repositories, other weakness classes) needs owner 3 for rules and the
framework-scope decision, and any new labels need the blind process in `docs/foundation/evaluation-second-reader.md`.

## Acceptance (4 Dec 2026)
Decided by Ibrahim Hamdy, delegated; the tech lead accepted it as an expert. The reasoning:
- The three E4 options were a different benchmark, rules for the OpenSSF classes, or the Express configuration corpus. The benchmark labels none of the
  four classes the `configuration` pack covers, so it cannot measure that pack. Writing rules for classes the benchmark covers would add
  scope the framework decision (ADR-017, Express only) rules out for R1. The corpus is the only option that measures something the product claims.
- The accepted gaps below stay open and are not hidden by accepting: one label author, labels made with Semgrep output in view, a
  selection by code search, and no judgement-heavy cohort. Accepting the cohort is not accepting its labels as sound. The second-reader
  protocol and the spent-holdout note in the evaluation protocol still apply.
- The cohort was already in use (frozen split, per-half baseline, gate evaluator, pilot design), so accepting it records what the work
  depends on. It makes no feasibility claim for any weakness class, and the pilot must say it measures a narrow slice.
- Thresholds are unchanged by this decision.
