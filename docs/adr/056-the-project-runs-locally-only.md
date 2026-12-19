# 056 The project runs locally only, so phase 5 and the hosting work are dropped

**Status:** accepted, 19 December 2026, decided by the product owner. Supersedes the phase-5 placement in
[ADR-053](053-the-four-phase-model.md) and withdraws the hosting work placed by [ADR-018](018-hosting-and-cost.md).

## Context

TraceX runs on one machine: the Docker compose stack in this repository, started on the owner's own computer and read at
`http://localhost:8080`. Everything that was not that machine had been left to the last phase: live targets, schedules,
the operator's break-glass, a dedicated analyzer host, a restore drill, a real object store, and a customer-held key.

On 19 December 2026 the product owner decided that the project runs locally only, on his own machine, and that hosting,
publishing and deployment come out completely.

## Decision

- The delivery model is four phases ([ADR-053](053-the-four-phase-model.md)).
- Phase 5 is dropped with every item it carried: D1/D2 live review, M1 schedules, OP1 break-glass, O2 the analyzer host,
  O3 the restore drill, O4 the object store, X1 as a phase item, and the customer-held key.
- The hosting and cost work of [ADR-018](018-hosting-and-cost.md) is withdrawn, not deferred: there is no deployment to
  place it in. Its questions stop being questions rather than being answered.
- The requirements that only phase 5 carried are withdrawn with the date and the reason: REQ-018 (a separately
  authorized live review), REQ-019 (a scheduled review) and REQ-032 (a break-glass access the owner can see). REQ-027 and
  NFR-008 lose the restore drill and keep the operational monitoring and the runbook they already had.
- Three claims the blueprint made and the build did not meet are withdrawn from the document rather than implemented:
  artifacts encrypted at rest, backups expiring after 35 days, and severity from CVSS v4. The first two describe a
  deployment this project does not have, and the third was a promise no work was doing.
- `backup_retention_days` leaves `configs/limits.json`. Nothing takes or expires a backup, and no planned work would read
  it.
- The S3 object store adapter in the storage package is deleted with its tests. It was unreachable: the application
  constructs the local store and only the local store, a bucket was O4, and O4 is withdrawn. What the storage port
  promises - private, immutable, versioned objects with a checked digest - is unchanged and is what the local store
  delivers.
- X1 expansion continues. It is not a phase item and it waits for no phase: it is the engine's continuous work.

## Consequences

- The local path is the product's path and the only one. The compose stack on the owner's machine is what "running it"
  means, and [operations](../operations.md) documents that path and nothing beyond it.
- SEC-007 (a live review needs a verified scope) and SEC-008 (scheduled work rechecks authorization) are withdrawn from
  the invariants: no delivered code can reach either. The sandbox's `live-gated` profile stays, as the refusal that keeps
  the static profile from ever being widened into a live one.
- There is no backup, no restore drill and no second host, so losing the machine loses the data. That is recorded rather
  than covered, and it is the price of running one machine.
- Reversing this is a new decision, not a resumption. A deployment brings back O2 to O4, the restore drill, the
  encryption-at-rest question and an object store, and each needs its own record.
