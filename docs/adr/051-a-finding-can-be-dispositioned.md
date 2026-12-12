<!-- docs-paths: historical -->
# ADR-051: A finding can be dispositioned by the person who owns the project

Status: **accepted** (12 Dec 2026), recorded by the product owner as part of the blueprint restructure. It records a
decision the build already carries; it does not change behaviour.

## Context
The only lever on a finding was an override of its priority, and the only state a finding could hold was `open`. "We
fixed it" and "the detector stopped seeing it" therefore read the same, and the same noise came back on every review
with no way to say it had been judged. A reviewer who cannot record a judgement re-reads the same finding every week,
which is the failure mode this product exists to avoid.

## Options considered
1. **Leave triage to a later phase.** Rejected: it is the smallest useful thing an owner can do with a finding, and
   without it a finding list has no memory.
2. **Make the disposition a field on the finding.** Rejected: an edited field keeps no history, and "who decided, when,
   and why" is the part that matters.
3. **An append-only disposition record, the newest row in force.** Chosen.

## Decision
- A finding can be dispositioned as `false_positive`, `accepted_risk`, `fixed`, or open again, with a required reason.
  Every row keeps its actor, its reason and its time, and the newest row is the state in force.
- An accepted risk may carry an expiry. An expired acceptance reads as open without anyone writing a row, so an
  accepted risk cannot become permanent by being forgotten.
- A finding marked fixed that a later review observes again is recorded as a regression by the review, not by the owner,
  so the reopening is visible rather than silent.
- A disposition is not a priority override. The override ([ADR-030](030-exploit-signals-override-and-finding-states.md))
  changes what the finding is ranked as; a disposition says what the owner decided about it. Both are audited and
  neither rewrites a stored report.

## Consequences
- The finding list stops repeating a judgement that was already made.
- A stored report is still what it was when it was published: a disposition changes the app's current view, not the
  record of a past review.
- The owner can be wrong, and the design accepts that: an accepted risk that lapses, and a fixed finding that comes
  back, are both visible rather than trusted.
