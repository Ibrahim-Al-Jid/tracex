# Phase 5 step zero, 10 December 2026

Step zero is the gate the rest of Phase 5 waits on (plan section 4, PR A): the seam that lets an observation say which
check produced it and what it looked at, the coverage table that says what was not looked at, the taxonomies the matrix
joins through, and the two repairs the plan calls honesty repairs. This record names what landed, commit by commit, with
the check that proved each, and it carries the close-out for phases 1 to 4, which are merged but were never recorded as
closed.

## The steps that landed

| Step | Commit | What it does | The check that proved it |
|---|---|---|---|
| 0.1 The two records, filled | `e4b91a2` | Migration 0031 and `schema.py` in step: `observations` gains `capability_id`, `rule_version`, `identity` and `payload_digest`; `findings` gains `cwe_id`, `severity` and `remediation`; `finding_occurrences` gains the typed evidence array; `coverage_rows` is created with one row per capability per target per run, four states and a reason code. No data rewrite | `backend/tests/test_seam_records.py` (24 tests) and `backend/tests/test_migrations.py` (34), then `ruff check backend loadtest` and `mypy src`, both clean |
| 0.2 Four adapters and one producer | `f7c3c82` | `normalizers/contract.py` gives every engine's output a `ToolOutput` that carries the tool's own count beside the observations built and constructs only when they add up. The five normalisers return it; the four drop sites that were silent now declare themselves (a vendored copy, an unsupported ecosystem, an advisory without its record, a check that passed). `dispatch/adapters.py` is the seam: `adapt()` reads an engine and hands back its observations plus the coverage row, `not_run()` writes `failed` with a reason for a tool that never ran | `backend/tests/test_adapters.py` (9 tests: the arithmetic per engine, the four declared drops, the two ways the guard fires, both coverage rows); 193 tests across the tool, runner, normaliser and static paths |
| 0.3 Coverage rows | `9761adb` | `coverage_row_plan()` derives one row per capability per target from the records the run already computes, and `publish()` writes them beside those records in the same transaction. A tree scanner writes one row for the snapshot, a lockfile reader one per lockfile it read, and a capability that did not run writes `failed` with a reason code instead of leaving a gap | `backend/tests/test_coverage_rows.py` (7 tests); 98 tests across the publish, run and coverage paths against a real database |
| 0.4 Four dedupe rules | `74e6f06` | The three merge behaviours the clusterer already had are written down where they apply, and the fourth is fixed: a dependency advisory collapses to the one name it shares, so one advisory reported as GHSA-xxxx by one scan and CVE-yyyy by another is one finding | `backend/tests/test_dedupe_rules.py`, one test per rule, plus the three cross-engine fixtures closing check 1 runs; `test_findings_identity.py` and the neighbouring suites (63 tests) still pass |
| 0.5 Taxonomies as data | `aa919b9` | `catalog/taxonomies/` holds CWE, the CWE Top 25 for 2025, OWASP Top 10:2025, the OWASP API Security Top 10 for 2023 and ASVS 5.0.0, each with its source and the day it was read. `deterministic/taxonomy.py` reads them; the registry refuses a weakness naming a CWE no file holds, and a tree with no readable taxonomy. The coverage matrix gains the CWE its row is built from, with its Top 25 rank where it has one | `backend/tests/test_taxonomies.py` (5 tests), `test_generate_coverage_matrix.py`, and `python scripts/generate_coverage_matrix.py --check` exit 0 against the regenerated `docs/security.md` |
| 0.7 The vocabulary closes | `02b8b8f` | `catalog/languages.json` names `text`, `toml`, `dockerfile` and the `any` sentinel; the registry refuses a record token the vocabulary does not name and a tree with no readable vocabulary; the language reader moved to `deterministic/vocabulary.py`, which removed one pinned boundary exception rather than adding one | 120 tests across the affected modules, including `test_language_vocabulary.py`, `test_check_folder_rules.py` and `test_backend_boundaries.py` with `COUNT_B_SIZE` lowered 3 to 2 |

## The steps that did not land

| Step | State | What is left |
|---|---|---|
| 0.6 The state bar, enforced | Not started | The `fixed` and `near_miss` fixture kinds, the promotion check demanding a real scan plus both, the five `supported` checks re-proved or demoted, and `docs/foundation/validation-ceiling.md` reconciled |

What is left is not half-done anywhere in the tree: nothing was left uncommitted, and no check state, fixture or document
was changed on its account.

## The closing checks re-run at step zero

Checks 1, 3, 4, 5 and 6 are the ones the plan re-runs here (section 6). Each result below is what ran on `74e6f06`.

| Check | Result | Evidence |
|---|---|---|
| 1. The three cross-engine fixtures pass, each producing two observations and one finding that keeps both observation ids | pass | `backend/tests/test_dedupe_rules.py::test_a_cross_engine_fixture_is_two_observations_and_one_finding`, parametrised over configuration, dependency and secret, each asserting one cluster and both observation ids |
| 2. Every capability that ran has a coverage row, a deliberately removed binary produces `failed`, and the report says the check did not run | partly met | The rows are written per capability per target and a capability that did not run writes `failed` with its reason (`test_coverage_rows.py`). The end-to-end case - a binary removed from the sandbox and the report read back - was not run: it needs the sandbox this pass could not build. The plan runs this check at the close of 5.3, not at step zero |
| 3. Every record above `planned` has all four fixture kinds, and the promotion check refuses a state without a real scan, a fixed fixture and a near-miss fixture | fail, not implemented | `FIXTURE_KINDS` in `deterministic/catalog.py` still holds `positive`, `clean`, `no_lockfile`, `partial`, `unmapped`, and `test_catalog_promotion.py` still does not demand the three proofs its docstring promises. This is step 0.6 |
| 4. The five `supported` checks are re-proved under that bar or demoted, and the matrix says which happened to each | not run | The bar does not exist yet, so there is nothing to re-prove under. The five are unchanged and the matrix still shows them `supported` |
| 5. The near-duplicate check passes: two concepts firing on the same line is a failure, not a merge | pass | `backend/tests/test_dedupe_rules.py::test_two_concepts_on_one_line_never_merge` |
| 6. The registry rejects a language token that is not in the vocabulary, and no record declares one | pass | `backend/tests/test_language_vocabulary.py`, on `02b8b8f`, re-run on `74e6f06` |

## Phases 1 to 4, closed

Each phase was merged without a dated record, so this is that record. The check that proved each phase is `ci-required`
green on the merge commit, read from the GitHub checks API on 10 December 2026, together with the suite the phase added
to the repository.

| Phase | Merge commit | Commits | `ci-required` on the merge commit | Suite the phase added |
|---|---|---|---|---|
| 1, truth and floor (PR #311) | `91defc2` | 20 | success | `test_backend_boundaries.py`, `test_catalog_promotion.py`, `test_run_agreement.py`, and the matrix reporting four numbers |
| 2, dead weight (PR #312) | `d6b3014` | 15 | success | 27 test files, including `test_stats_first_result_stage.py`, `test_tool_cache_setting.py`, `test_unique_violation.py` and `test_units_stage_parameter.py` |
| 3, the restructure (PR #313, merged on the branch) | `b7fd5b0` | 41 | success | 118 test files, and the nine records under `docs/records/`, among them the advisory refresh, the coverage matrix and the gitleaks and trivy live runs |
| 4, one engine, one seam (PR #314) | `f324b3d` | 18 | success | 40 test files, including `test_engine_owns_only_its_tables.py` and `test_run_cancel_path.py` |

Each of the four merge commits carries 21 check runs. `ci-required` succeeded on all four; the runs that did not report
success were skipped by a path filter, which is recorded here as skipped rather than counted as green.

## What this pass did not verify

- `ci-required` on the last commit of the branch: the run is triggered by the push and its result is not in this record.
- The pipeline tests that need `bubblewrap` skip in the sandbox this pass ran in. They are exercised by CI and by
  nothing else here.
- The phase 1 to 4 close-out reads the merge commits and their checks. It does not re-verify the proof each of those
  phases claimed at the time; their own records, where they exist, are the evidence for that.
