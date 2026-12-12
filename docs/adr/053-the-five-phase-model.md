# 053 The five-phase model is the roadmap

**Status:** accepted, 12 December 2026. Supersedes the six-phase roadmap of [ADR-018](018-hosting-and-cost.md).

## Context

The blueprint became the design baseline when it was rewritten as design, and it describes five phases: the review
product, the engine, evidence beyond the source tree and the engine's own proof work, the finding lifecycle and action,
and live targets, schedules, the operator and the deployment. Every work item the six-phase roadmap carried appears in
one of those five tables.

The six-phase roadmap had been propagated across the tracker and several pages while only the blueprint moved. Two
numbering schemes then named different work by the same number, so a reader could not tell which one a page meant, and a
work item's phase depended on which page you read.

## Decision

The blueprint's five phases are the roadmap. The sixth phase is gone as a phase, not deferred: its items are work items
of phase 5, together with the items the six-phase plan called phase 5. Work-item ids do not change. The phase an item
belongs to is the phase whose table carries it in `docs/blueprint/07-delivery.md`, which is the design baseline and now
the roadmap too.

Phase numbers in `docs/status.md`, `docs/gaps.md`, `docs/requirements-traceability.md`, `docs/security.md`,
`docs/operations.md`, `docs/quality.md` and `docs/foundation/phase-boundary.md` mean the blueprint's five from this date.

## Consequences

- A page that says "Phase 6" is wrong, and is corrected as it is found.
- Where the tracker and the blueprint place an item differently, the blueprint wins. The tracker's phase column is the
  place that gets corrected.
- ADR-018 placed the hosting and cost work in phase 6. That placement is superseded here; the decision itself, that
  hosting and cost are deployment work, is unchanged, and the work now sits in phase 5 as O2 to O4.
