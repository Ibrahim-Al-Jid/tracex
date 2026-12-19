# 053 The four-phase model is the roadmap

**Status:** accepted, 19 December 2026. Supersedes the six-phase roadmap of the earlier plan.

## Context

The blueprint became the design baseline when it was rewritten as design, and it describes four phases: the review
product, the engine, evidence beyond the source tree and the engine's own proof work, and the finding lifecycle and
action. Every work item the six-phase roadmap carried appears in one of those four tables.

The six-phase roadmap had been propagated across the tracker and several pages while only the blueprint moved. Two
numbering schemes then named different work by the same number, so a reader could not tell which one a page meant, and a
work item's phase depended on which page you read.

## Decision

The blueprint's four phases are the roadmap. The phase an item belongs to is the phase whose table carries it in
`docs/blueprint/07-delivery.md`, which is the design baseline and now the roadmap too. Work-item ids do not change.

Phase numbers in `docs/gaps.md`, `docs/requirements-traceability.md`, `docs/security.md`, `docs/operations.md`,
`docs/quality.md` mean the blueprint's four from this date.

## Consequences

- A page that says "Phase 5" or "Phase 6" about a delivery phase is wrong, and is corrected as it is found. The dated
  records under `docs/records/` are the exception: they are kept as they were written, with the numbers of the day.
- Where the tracker and the blueprint place an item differently, the blueprint wins. The tracker's phase column is the
  place that gets corrected.
