# 057 A refused link is an error with its reason, not a coverage record

**Status:** accepted, 21 December 2026, approved by the product owner the same day. Amends the acceptance criterion of
P6.2 as it is written in `docs/blueprint/07-delivery.md`.

## Context

The blueprint's P6.2 row says a verified link between two artifacts is recorded, and that an unverified one takes a
coverage record with its reason. Read literally, that asks the review to carry a coverage row for a link the owner
declared to something that does not exist.

Two things are wrong with that reading, and both were found while building the schema for it:

- A link to a version that is not in the project is a mistake in the request, not a fact about the review. The request
  names a side that cannot be resolved, and the answer to a request that names something absent is a refusal with the
  reason - the same answer this project gives everywhere else - not a row inside a report that a later reader has to
  interpret.
- Coverage means "what the review looked at, and why it did not look at something". A link nobody could resolve was never
  a target of the review. Putting it in coverage would make the coverage table a place where request errors accumulate,
  and a reader counting what ran would have to know which rows are not about the review at all.

## Decision

The criterion is reworded, in two parts:

- **A link to a side that does not exist, or to a version that has been superseded, is refused with `422` and the reason
  in the error.** No coverage record is written for it and no rejection table exists. The refusal is the record: it is
  the API's answer to the request, and the request can be corrected.
- **A link that is stored and could not be verified carries `state = 'unverified'` and its reason.** The row exists
  because the owner's declaration exists, and the report says so; the run writes the coverage record for the link **in its
  own scope**, because at that point the review did look at it and could not confirm it.

Re-verification replaces the row's state rather than appending a second row, so one ordered pair is one statement whose
verdict is the last one taken. The actor of a check is in `audit_events`, which is where this project records who did a
thing.

The row says it is not a check in the column every reader keys on: its `check_id` is `artifact-link:<left artifact version
id>:<right artifact version id>`, and the run's check counts and its limitations leave any `check_id` with that prefix out,
while the report's coverage records still carry the row with its reason (`coverage.LINK_CHECK_PREFIX`, `is_link_row`).
`unverified` is therefore the one coverage state no check carries.

## Consequences

- The deviation from the blueprint text is recorded here rather than absorbed into code. The product owner ordered the
  rewording on 21 December 2026 and accepted this form of it the same day, so the criterion below is the one that stands
  and the chapter's sentence is the one that is superseded.
- `artifact_links` needs a `reason` that is required exactly when the state is not `verified`, which the check constraint
  enforces rather than a service remembering to.
- P6.2's acceptance test is: a link naming a missing side answers 422 with the reason and writes no coverage row; a link
  that is stored and unverified appears in the report with its reason and takes a coverage record in the run's scope.
- The blueprint is not edited. It is the design baseline, and a deviation from it is an ADR, not an edit to the chapter.
