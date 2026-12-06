# Phase 2

Status: Planned; implementation not established by this snapshot. Alongside the Blueprint's E1 it carries the Phase 1
follow-ons that belong here, as work: a live run for the reviewer and the dependency specialist, capability promotion,
the Semgrep exit-2 measurement, and the OSV advisory refresh.

| Task | Phase | Depends | Owner role | Deliverable / acceptance evidence |
|---|---|---|---|---|
| E1 | Phase 2 | P5/G1/Q1 | API/AppSec | OpenAPI and imported evidence; TEST-007 |
| E2 | Phase 2 | P5 | AI/AppSec | a live run with the conditional reviewer and the dependency specialist |
| E3 | Phase 2 | P5 | AI/AppSec | capability promotion, one capability at a time |
| E4 | Phase 2 | P3/Q1 | QA/Platform | the Semgrep exit-2 flake measured and decided |
| E5 | Phase 2 | P3 | AppSec/Platform | the OSV advisory refresh |

## What each item needs, and what proves it

| Task | What it needs | How it is proven |
|---|---|---|
| E1 | the OpenAPI and imported-evidence work of the Blueprint (REQ-011) | TEST-007 |
| E2 | a fixture that carries a lockfile, so the dependency specialist has an advisory to read, and a `needs_review` candidate, so the reviewer has a candidate that is not already validated; a ready model connection with code sharing on | one recorded live run in which AGT-002 executes and AGT-003 reviews, its report JSON committed beside the record, and the record linked from [validation-ceiling](../foundation/validation-ceiling.md). The 6 December run closed the specialist half only: the reviewer skipped because the only candidate validated, and the dependency specialist skipped because the fixture has no lockfile |
| E3 | per capability: a stated limitation, a positive fixture that yields the weakness in CI, a clean fixture that yields nothing, and its test references. WK-002, WK-003 lifecycle and WK-003 unpinned range have no `limitations` block yet, so they need one written first; the other six have it | each promotion moves one record from `implemented` to `supported`, with [validation-ceiling](../foundation/validation-ceiling.md) recording what moved and on what evidence and `backend/tests/test_validation_ceiling.py` updated in the same change. The nine are WK-002, WK-003 lifecycle, WK-003 unpinned range, WK-014, WK-015, WK-016, WK-017, WK-018 and WK-019. A weakness with no family predicates cannot reach E3 whatever its state, so predicates are part of the same item |
| E4 | the shard jobs the pre-registered condition asks for: 300 after `2442a4a7`, of which 44 have been counted (about 15 percent) | the completed count in [ci-failures/2026-12-05-semgrep-exit-2.md](../foundation/ci-failures/2026-12-05-semgrep-exit-2.md) and the decision it triggers: fewer than 8 hits keeps `--jobs 1`, otherwise it is reverted. If exit 2 recurs first, the logged facts line (exit code, elapsed, peak RSS, stderr class) is the diagnosis input |
| E5 | an advisory source that can be fetched again (the OSV export) and a place to record the snapshot's date and model version | a refresh that produces a new dated snapshot, a report that names the snapshot's date in its limitations, and [dependency-scan](../foundation/dependency-scan.md) recording the refresh path instead of one export |

Use the [Blueprint](../../TraceX_Blueprint/08-delivery.md) for detailed requirements. Record implementation, actual functional tests, integration and limitations in the [roadmap](../roadmap.md).
