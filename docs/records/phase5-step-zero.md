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
| 0.6 The state bar, enforced | `bc0aba5` | `FIXTURE_KINDS` gains `fixed` (the positive tree with the problem corrected, on which the check must stay quiet) and `near_miss` (a tree that looks like the problem and is not). `test_catalog_promotion.py` refuses `integrated`, `functionally_verified` and `supported` without all four kinds on disk and without a scan record under `docs/records/` naming the capability. The five `supported` checks got both new trees and were re-run against all four kinds with the pinned engines; none was demoted | `backend/tests/test_catalog_promotion.py`; the scans and their counts in `docs/records/live-runs/2026-12-10-step-zero-promotion-scans.md`; the matrix names the five as re-proved |
| 0.7 The vocabulary closes | `02b8b8f` | `catalog/languages.json` names `text`, `toml`, `dockerfile` and the `any` sentinel; the registry refuses a record token the vocabulary does not name and a tree with no readable vocabulary; the language reader moved to `deterministic/vocabulary.py`, which removed one pinned boundary exception rather than adding one | 120 tests across the affected modules, including `test_language_vocabulary.py`, `test_check_folder_rules.py` and `test_backend_boundaries.py` with `COUNT_B_SIZE` lowered 3 to 2 |

## The steps that did not land

| Step | State | What is left |
|---|---|---|

Nothing in the step is half-done anywhere in the tree: nothing was left uncommitted, and every step either landed with
its proving check or did not start.

## The closing checks re-run at step zero

Checks 1, 3, 4, 5 and 6 are the ones the plan re-runs here (section 6). Each result below is what ran on `74e6f06`.

| Check | Result | Evidence |
|---|---|---|
| 1. The three cross-engine fixtures pass, each producing two observations and one finding that keeps both observation ids | pass | `backend/tests/test_dedupe_rules.py::test_a_cross_engine_fixture_is_two_observations_and_one_finding`, parametrised over configuration, dependency and secret, each asserting one cluster and both observation ids |
| 2. Every capability that ran has a coverage row, a deliberately removed binary produces `failed`, and the report says the check did not run | partly met | The rows are written per capability per target and a capability that did not run writes `failed` with its reason (`test_coverage_rows.py`). The end-to-end case - a binary removed from the sandbox and the report read back - was not run: it needs the sandbox this pass could not build. The plan runs this check at the close of 5.3, not at step zero |
| 3. Every record above `planned` has all four fixture kinds, and the promotion check refuses a state without a real scan, a fixed fixture and a near-miss fixture | pass | `FIXTURE_KINDS` holds `fixed` and `near_miss`; `test_catalog_promotion.py::test_an_earned_state_needs_a_scan_a_fix_and_a_near_miss` and `::test_the_fixture_kinds_the_bar_needs_are_declared`, on `bc0aba5` |
| 4. The five `supported` checks are re-proved under that bar or demoted, and the matrix says which happened to each | pass | All five re-proved, none demoted: `docs/records/live-runs/2026-12-10-step-zero-promotion-scans.md` carries the counts per fixture kind and the command per tool, and the coverage matrix carries the line naming the five as re-proved against a scan record |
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

## What the seam added, column by column

Step 0.1's failure condition is "a column duplicates something already on the record", which cannot be judged from a
summary, so the columns are named here. Both records existed before this step: nothing was created for observations,
findings or occurrences, and the step added columns to each.

| Table | Columns added | Why they are not already there |
|---|---|---|
| `observations` | `capability_id`, `rule_version`, `identity`, `payload_digest` | An observation carried `rule_id`, which names the rule but not the capability that ships it, nor the rule's version, nor what the observation is about beyond its locator. `identity` is the stable subject - a package and version, a secret's path and rule, a check and its line - which the merge groups on. `payload_digest` is the hash of the normalised payload, so a changed payload is visible without diffing JSON |
| `findings` | `cwe_id`, `severity`, `remediation` | The finding carried none of the three. `severity` on the risk assessment is per occurrence and policy-computed; this one is the weakness's declared default. `remediation` is the sentence a reader gets on the finding rather than after opening the weakness record |
| `finding_occurrences` | `observations` (JSONB) | The occurrence linked its evidence through a join table. The typed array is the same evidence as the report reads it, in one row, ordered, so a reader of one occurrence does not have to reconstruct it |

One of these is a copy and is worth saying so: `findings.cwe_id` restates the weakness record's `cwe` list. It exists so a
report can show the CWE without joining the weakness, and since step 0.5 the taxonomy resolves that CWE's name from the
weakness anyway, which weakens the case for the column. It is nullable and nothing reads it yet. If he would rather not
carry a copy, dropping it is one migration and one line of schema, and no reader changes.

## The two vocabularies: six states on the record, four on the row

`coverage_records`, which the report reads, has held six states since long before this phase: `executed`, `skipped`,
`unsupported`, `not_applicable`, `failed` and `budget_limited`. The new `coverage_rows` table has four: `executed`,
`failed`, `skipped`, `not_applicable`. That is deliberate, and the mapping is in `coverage_row_plan()`:

- `unsupported` becomes `not_applicable`: the engine does not support that framework, which is not a failure of the check
  and not a target it was pointed at.
- `budget_limited` becomes `skipped` with the reason on the row: the run stopped before it finished, which is what a skip
  says. It is produced by the validation and specialist stages for an agent, not by a capability, so no capability row
  carries it today; the mapping is there so that if one ever does, it does not read as a failure.
- anything unrecognised becomes `failed`, never a silent pass.

The plan asks for four states and a reason code on the row, so the row holds four. The record keeps six because the report
distinguishes an unsupported framework from a skipped check, and a budget-limited run from a failed one, and those
distinctions are the report's to make. Two vocabularies for one idea is a cost; the alternative was a row table that
cannot say "the run ran out of budget" without inventing a sixth state per target.
