<!-- docs-paths: historical — a dated record of what happened; the paths it names are the ones that existed when it was written. -->
# Milestone: the generated coverage matrix (7 December 2026)

- Date: 2026-12-07T02:17:00Z
- Branch: `feat/tracex-coverage-and-records`
- Commit: `c1f4461` (the generator), `552a47c` (its tests), `59ae384` (the CI job)
- Command: `python scripts/generate_coverage_matrix.py --check`
- Exit code: 0
- Result: `docs/security.md matches the registry`

## What the matrix says

The matrix is generated from `load_registry()`, the call the pipeline makes, and it says only what the records carry: a
summary, one row per check (languages, frameworks, tool and version, support state, evidence required), and one entry per
check with every limitation sentence its record states. The JSON itself stays where it is edited.

No count is written into the page by hand. The summary's numbers are computed from the registry on every run, so the page
states whatever the records hold when it is generated, and the `coverage-matrix` job fails when the committed section and
the registry disagree. This record does not repeat those numbers: a second copy would be out of date the first time a
check moved, and the set of capability ids is what the page is held to, not a total.

The matrix is a marked section of `docs/security.md`, between `<!-- generated: coverage-matrix -->` and
`<!-- /generated: coverage-matrix -->`, which is how the authorization matrix is kept in that file too. The generator
rewrites what is between the markers and leaves every other line of the page alone, so the prose, the authorization
matrix and the capability inventory around it stay whoever wrote them.

## What ran

- `python scripts/generate_coverage_matrix.py`: wrote the page, exit 0.
- `python scripts/generate_coverage_matrix.py --check`: matches the registry, exit 0.
- `python -m ruff check scripts/generate_coverage_matrix.py backend/tests/test_generate_coverage_matrix.py`: clean.
- `python -m pytest --noconftest tests/test_generate_coverage_matrix.py -q`: 10 passed (row order, summary counts, a row
  carrying its record, determinism, splicing replacing the section and leaving the rest of the page alone, a run leaving
  everything outside the section byte-identical, a page without the marker pair refused rather than appended to, the
  committed section being the one the registry renders, and set equality between the committed section's capability ids
  and the registry's, which is also shown to fail on a swap that keeps the total the same).

## What did not run

- No CI run of this branch when the record was written: the `coverage-matrix` job and the rest of the suite start with
  the push that opens the pull request. Read the Actions run for the branch head.
- The section is generated from `capabilities/`, `rules/` and `catalog/weaknesses/` today. The engine move landed on 7
  December and moved the weakness records, the tool definitions and the advisory data into `catalog/`; the check records
  themselves are still in `capabilities/`, and the registry reads the engine folder first and falls back to the old one.
  Once the last check moves, `load_registry()` reads `catalog/checks/<id>/check.json` and this script does not change.
- No model call: no provider key exists here.

## After the record was written

The branch was rebased onto the docs layout (Rana's #247) on 7 December 2026. The commit ids above are the rebased ones.
The matrix moved from a page of its own into the section of `docs/security.md` described above, because that layout puts
the authorization matrix and the coverage matrix in one file.
