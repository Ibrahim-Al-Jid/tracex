<!-- docs-paths: historical — a dated record of what happened; the paths it names are the ones that existed when it was written. -->
# Milestone: the traceability check and its CI job (7 December 2026)

- Date: 2026-12-07T02:16:00Z
- Branch: `feat/tracex-traceability`
- Commit: `c1f3449` (the check), `e60847e` (its tests), `2f0b2d4` (the CI job)
- Command: `python scripts/check_traceability.py` and `python -m pytest --noconftest tests/test_check_traceability.py`
- Exit code: 0 and 0
- Result: 35 rows, 35 requirements, 0 problems; 13 tests passed

## What the check refuses

`scripts/check_traceability.py` reads the requirements from the Blueprint (the register in `01-product.md` and the
delivery table plus its NFR line in `08-delivery.md`) and the rows from `docs/requirements-traceability.md`, and fails
on:

1. a requirement declared in the Blueprint with no row;
2. a row for a requirement the Blueprint does not declare;
3. a row naming a repository path that does not exist;
4. a `proved` row that names no test file, because a TEST id alone is a design mapping;
5. an `unproven` row that names a test file, or that does not name the gap ledger.

It also refuses a duplicate row, a row with missing columns, and a status outside `proved`, `partial`, `unproven`.

## What proves the check fails when it should

`backend/tests/test_check_traceability.py` builds a throwaway checkout for each refusal and asserts the exact message,
plus the page in this checkout passing its own check. The refusals are proved by failing tests, not by reading the code:
13 passed on `2f0b2d4`.

One defect the tests found, and it was fixed in the check rather than in the test: the delivery chapter writes
`NFR-001/007 -> TEST-012`, and the parser read that as one id and lost NFR-007. The id is now expanded to both, so a
requirement written in that shortened form still has to have a row.

## What the CI job does

`.github/workflows/ci.yml` gained a `traceability` job: checkout, Python 3.12, `python scripts/check_traceability.py`.
It installs nothing, because the check is stdlib only, and it needs no database. On `2f0b2d4` the job passed.

## What did not run

- The CI job runs the check against the committed page only. It does not inject a broken page: a deliberately broken
  row is proved in the test file, which runs in the backend shards, not in the CI job.
- The job is meant to sit after Rana's docs-path job (plan page 28). `scripts/check_docs_paths.py` and its job are not on
  main, so this job is appended to `ci.yml` on today's main and will be rebased onto that pull request when it lands. It
  does not depend on it.
- No model call: no provider key exists here.

## Note on line 14 (added 2026-12-26, nothing above it changed)

The full target `docs/blueprint/08-delivery.md` is today's documented interpretation of the bare name that line 14
carries. It is not the line's own wording and not a quotation of it.
The removal is verified rather than assumed: commit `49cd04da8f6a` has exactly one parent, `aa7b3bcf5b03`, the file is
present at that parent and absent at the commit. The reference is therefore a proved removal on that evidence - the
file that name stands for existed, and that commit is what removed it.
