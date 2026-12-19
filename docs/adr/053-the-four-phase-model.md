# 053 The four-phase model is the roadmap

**Status:** accepted, 12 December 2026. Amended 19 December 2026: the model is four phases, not five, because phase 5
was dropped ([ADR-056](056-the-project-runs-locally-only.md)). Supersedes the six-phase roadmap of
[ADR-018](018-hosting-and-cost.md).

## Context

The blueprint became the design baseline when it was rewritten as design, and it described five phases: the review
product, the engine, evidence beyond the source tree and the engine's own proof work, the finding lifecycle and action,
and live targets, schedules, the operator and the deployment. Every work item the six-phase roadmap carried appeared in
one of those five tables.

The six-phase roadmap had been propagated across the tracker and several pages while only the blueprint moved. Two
numbering schemes then named different work by the same number, so a reader could not tell which one a page meant, and a
work item's phase depended on which page you read.

## Decision

The blueprint's phases are the roadmap. The sixth phase is gone as a phase, not deferred: its items are work items of
the phase whose table carries them. Work-item ids do not change. The phase an item belongs to is the phase whose table
carries it in `docs/blueprint/07-delivery.md`, which is the design baseline and now the roadmap too.

Phase numbers in `docs/gaps.md`, `docs/requirements-traceability.md`, `docs/security.md`,
`docs/operations.md`, `docs/quality.md` and `docs/foundation/phase-boundary.md` mean the blueprint's phases from this
date.

## Amendment, 19 December 2026: four phases

The product owner decided that TraceX runs locally only, on his own machine, and that hosting, publishing and deployment
come out completely ([ADR-056](056-the-project-runs-locally-only.md)). Phase 5 was live targets, schedules, the
operator's break-glass and the deployment, and hosting was the only thing that phase existed for, so it is dropped rather
than deferred and the model is four phases. Its items are not moved to another phase: they are withdrawn with the
requirements they carried. Expansion (X1), the one item of that table that was not deployment work, continues inside the
engine as continuous work rather than as a phase item.

## Consequences

- A page that says "Phase 6", or that says "Phase 5" about a delivery phase, is wrong and is corrected as it is found.
- Where the tracker and the blueprint place an item differently, the blueprint wins. The tracker's phase column is the
  place that gets corrected.
- ADR-018 placed the hosting and cost work in phase 6, and this record moved it to phase 5. ADR-056 withdraws that work
  altogether. What this record decided, that a phase number must mean one thing on every page, still holds.
