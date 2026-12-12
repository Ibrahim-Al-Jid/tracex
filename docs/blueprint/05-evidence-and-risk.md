# TraceX — Evidence, risk and the report

**Design baseline.** Owns how an observation becomes a published finding, how a finding is scored, what the owner can do
with it, and what a report contains. [Index](README.md).

## Evidence levels

Evidence is graded, and the grade is what separates a claim from a finding.

| Level | Meaning |
|---|---|
| E0 | invalid or missing: no locator, a locator that does not resolve, or a digest that does not match |
| E1 | resolvable and attributable: the evidence exists in the snapshot and came from a named source |
| E2 | relevant to the claim: the evidence is about the thing the candidate says it is about |
| E3 | every predicate of the weakness's validation family is satisfied, and the contradictions are addressed |
| E4 | an independent verification in an authorized environment |

`validated` requires E3 or better. `needs_review` keeps a plausible but incomplete claim out of the confirmed count.
`rejected` excludes a claim the evidence does not support. E1 never implies a vulnerability, and a family with no
predicates can never reach E3.

The predicates are code (`backend/src/tracex/deterministic/adjudicate/validation.py`), because a predicate is logic, not
a fact. Which family judges a weakness is the weakness record's field, mirrored in the generated `catalog/families.json`
([detection](04-detection.md)).

## From observation to finding

1. A tool or an agent produces an observation: a capability, a rule, a normalized locator, a claim, a payload digest and
   a coverage state.
2. Evidence is resolved against the snapshot the review ran on: the file, the span, the digest. A reference that does not
   resolve is rejected, and the candidate that depended on it goes with it.
3. A candidate groups the evidence that supports and contradicts it, with roles. The origin - which tool or which
   specialist - stays attached.
4. Validation runs the family's predicates and records an append-only decision: the method, the policy version, the
   evidence level, the predicate results, the contradictions and the rationale.
5. A validated occurrence is published as a finding. A finding is identified by a fingerprint that excludes the run and
   the snapshot, so the same problem in the same place is the same finding across reviews; an occurrence pins one run,
   one scope and one revision.

Candidates are grouped only where the canonical weakness and the logical root cause match. Never on a CWE alone, never on
a file alone. Two different concepts firing on one line stay two findings. An advisory reported under two aliases
collapses to the one identity it shares.

## Risk

One policy, `RISK-001`, and it is versioned per assessment.

- **Severity is a target, not what the build does.** The design is that severity comes from CVSS v4 when a complete
  vector is justified, with a supplied v3.x advisory score preserved separately rather than converted, and that a missing
  mandatory metric leaves the severity unassessed and labelled provisional with the missing metrics named, never guessed.
  The build takes `default_severity` from the reviewed weakness record and produces no vector, no score and no
  provisional state, and the assessment is written with `score`, `vector` and `cvss_version` left null. Whether the claim
  is withdrawn or CVSS is implemented is the product owner's decision; the divergence is recorded in
  [the delivery chapter](07-delivery.md) and in [gaps](../gaps.md).
- **Bands.** none 0; low 0.1-3.9; medium 4-6.9; high 7-8.9; critical 9-10.
- **Confidence** is high when every evidence requirement of the family is satisfied and nothing contradicts it, medium
  when the gap is contextual, low for an unverified indicator, unknown when unassessed. Confidence never changes CVSS.
- **Priority.** rejected is excluded; needs review is triage; validated with critical severity is P0, high is P1, medium
  is P2, low or none is P3; unassessed is triage. A validated finding on a declared internet-facing critical asset, or
  one that matches a KEV entry, is escalated one band, and the escalation and the original severity are both recorded.
  Nothing is downgraded for unknown reachability.
- **Exposure is a declaration.** The asset owner sets exposure and criticality; nothing derives them from a port, a
  framework or a configuration, and an asset nobody declared behaves as it did before the escalation existed
  ([ADR-036](../adr/036-exposure-escalation-from-a-declaration.md)).

The owner can override a finding's priority with a reason. The override is append-only, replaces the computed priority in
later reviews, leaves stored reports exactly as they were, and is not a disposition
([ADR-030](../adr/030-exploit-signals-override-and-finding-states.md)).

## Lifecycle

A finding carries a state the owner sets, not the tool: `false_positive`, `accepted_risk`, `fixed`, or open again. The
newest row is in force; an accepted risk may carry an expiry, and an expired one reads as open without anyone writing a
row. A finding marked fixed that a later review observes again is recorded as a regression by the review, so the
reopening is visible rather than silent. Every row keeps its actor, its reason and its time
([ADR-030](../adr/030-exploit-signals-override-and-finding-states.md)).

Across reviews, a finding that was observed before and is not observed now is `not_observed` only when the file was read
and a check for that weakness executed; otherwise it is `not_comparable`, with the reason. Absence is never resolution:
a missing finding is not "fixed" because a run did not see it.

## The report

A published report is one immutable body, and everything a reader sees renders from it.

The body carries: the schema version, the run and its status, the snapshot and the scopes, the findings with their risk
projections, the coverage counts, the exclusions, and the limitations. It carries a finding's code block only when the
block was read from the snapshot, masked, digest-checked and stored inside one budget for the whole report, spent worst
severity first; the report says how many blocks it left out. A body written before a field existed prints what it has and
says so; it never looks a value up at render time, because a page that is a record of last week's review must not print
today's database.

**The PDF** is the short form: a header on every page with the project, the asset, the review, when it was generated and
the status; a verdict that leads with incompleteness when the run did not finish; the counts of findings, validations,
failed, skipped and inapplicable checks; the excluded paths when anything was excluded; a findings table ordered by
priority, then severity, then location; one block per finding with its location, risk fields, how it was validated, its
digests, the suggested resolution and the stored code block; the limitations; and one closing line that points at the app
for per-check detail.

The PDF prints no coverage table and no run metadata, deliberately. A printed coverage table is not read, and the
per-check answer is only usable where it can be filtered check by check, which is the app. Because the paper carries no
coverage table, publish guarantees a limitation line for every check that did not run and did not simply not apply, and
the renderer refuses a body that breaks that guarantee rather than print a count nobody can explain. Run-specific
limitations keep their numbers and come first; the standing policy text follows unnumbered under its own heading.

The file is named `TraceX-<project-slug>-<YYYY-MM-DD>.pdf`, with an ordinal for a second report of the same day, stamped
at publish and frozen.

**The JSON export** is the stored body and its digest, served as a document. **The SARIF export** is phase 3: it renders
the same stored body, so that a finding can reach a repository's code-scanning surface without a second renderer deciding
what the review said.

## Behind the report

The owner can read the tool runs a review started and the raw output a tool kept, for their own project only. That is
what a disputed finding is answered with: the tool's own words, not a summary of them
([ADR-052](../adr/052-the-owner-can-read-a-tool-s-raw-output.md)). The output is the least redacted material the product
holds, it lives for the raw-diagnostic window, and once that window has passed the answer says the output is gone.

## Redaction

Evidence shown to a reader is text, never HTML. A secret finding is reported by its rule, its locator and an excerpt whose
secret shapes are replaced before the window is cut; a line that held nothing but the secret becomes a placeholder with a
count of the masked lines. A block whose masking cannot be verified is withheld rather than shown.

What that does not promise: the masker covers the credential shapes the product recognises, and a secret in a shape it
does not recognise is stored as written, in a body that from then on holds source text. Retention covers that body, and
[platform security](06-platform-security.md) says so where the guarantee would otherwise be implied.
