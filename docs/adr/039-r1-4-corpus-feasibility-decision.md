# ADR-039: Corpus feasibility for R1.4 (task E4)

Status: proposed for owner 5 (evaluation) and the tech lead. Not a feasibility claim for any weakness class.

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

## Amendment (4 Dec 2026): status and what is waiting on Ibrahim Hamdy
- Status stays **proposed**. Nobody with the authority to accept it has accepted it. The cohort is already in use (the frozen split,
  the rules-only baseline per half, the gate evaluator and the pilot design all rely on it), so the decision is in effect by
  use but not by acceptance. That is a gap in the record, not an approval.
- To accept: Ibrahim Hamdy (tech lead) and owner 5 (evaluation) change the status line to `accepted` with the date and who decided.
  Until then, no document may say the cohort decision was accepted.
- Accepting does not close the accepted gaps above. They remain open and are carried in `docs/foundation/known-gaps.md`.
