# Coverage eligibility decided by language when no scan plan is passed (13 December 2026)

<!-- docs-paths: historical -->

This was a section of the gap ledger, moved out of it on 2 January 2027 and unchanged, so that
[docs/gaps.md](../../gaps.md) carries only what is open. Its paths, counts and dates are as they were when it was
written.

`compute_coverage` in `backend/src/tracex/modules/reviews/coverage.py` takes `plan: Any = None`, and with no plan it
decides eligibility by language alone through `eligible_files`, taking `not_applicable` and `skipped` from the
capability's own `applicability.when_missing`. The docstring says as much: "without one, language alone decides, as in the
foundation spike".

No production path takes it. Both callers pass a real `ScanPlan` - `backend/src/tracex/engine/stages/static.py` and
`backend/src/tracex/engine/stages/publish.py` - so the fallback is reachable only from a future caller.

What keeps it there is the tests: the no-plan path is what twelve calls in nine test functions exercise, and those nine
are among the 25 tests in `backend/tests/test_coverage_config_path.py`, `backend/tests/test_findings_identity.py` and
`backend/tests/test_framework_scope.py`, covering `tool_configs`, the framework records and the `not_applicable` and
`skipped` states. Removing the fallback is a signature change plus a plan fixture those three files share, not a
one-line deletion, which is why it is recorded rather than done.

The question it leaves open is a blueprint one. If the scan plan owns eligibility, as C6 states, this fallback is a
conformance gap and the fix is the signature change above, not a permanent second way to decide. If it is meant to stay
for a caller that has no plan, that reason belongs here. Recorded so the next reader picks a direction instead of
reading the code as "decided: language decides".
