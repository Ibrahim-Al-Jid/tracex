# Phase 5 step zero, 10 December 2026

Step zero is the gate the rest of Phase 5 waits on (plan section 4, PR A): the seam that lets an observation say which
check produced it and what it looked at, the coverage table that says what was not looked at, the taxonomies the matrix
joins through, and the two repairs the plan calls honesty repairs. This record names what landed, commit by commit, with
the check that proved each, and it carries the close-out for phases 1 to 4, which are merged but were never recorded as
closed.

## The steps that landed

| Step | Commit | What it does | The check that proved it |
|---|---|---|---|
| 0.1 The two records, filled | `42c7ece` | Migration 0031 and `schema.py` in step: `observations` gains `capability_id` and `rule_fingerprint`, and nothing else. The finding and the occurrence gain nothing: their CWE, declared severity and remediation are the weakness record's, read through `weakness_id`, and their evidence is `finding_evidence` rows. No data rewrite | `backend/tests/test_seam_records.py` (15 tests) and `backend/tests/test_migrations.py` (34), then `ruff check backend loadtest` and `mypy src`, both clean |
| 0.2 Four adapters and one producer | `f7c3c82` | `normalizers/contract.py` gives every engine's output a `ToolOutput` that carries the tool's own count beside the observations built and constructs only when they add up. The five normalisers return it; the four drop sites that were silent now declare themselves (a vendored copy, an unsupported ecosystem, an advisory without its record, a check that passed). `dispatch/adapters.py` is the seam: `adapt()` reads an engine and hands back its observations plus the coverage row, `not_run()` writes `failed` with a reason for a tool that never ran | `backend/tests/test_adapters.py` (13 tests: the arithmetic per engine, the four declared drops, the two ways the guard fires, both coverage rows); 193 tests across the tool, runner, normaliser and static paths |
| 0.3 Coverage per target | `9761adb` | `coverage_records` gains a `target` column and its unique key widens to include it, so one check pointed at several files is several rows. `coverage_rows()` derives those rows from the records the run already computes, in the record's own state vocabulary, and `publish()` writes them in the same transaction. A tree scanner writes one row for the snapshot, and so does a check that did not run; a lockfile reader splits into one row per lockfile only when it left one unread, `executed` for the ones it read and `skipped` with the reason naming the one it did not, so a lockfile nobody opened is a row rather than an absence | `backend/tests/test_coverage_rows.py` (9 tests) and the coverage section of `backend/tests/test_seam_records.py`; 98 tests across the publish, run and coverage paths against a real database |
| 0.4 Four dedupe rules | `74e6f06` | The three merge behaviours the clusterer already had are written down where they apply, and the fourth is fixed: a dependency advisory collapses to the one name it shares, so one advisory reported as GHSA-xxxx by one scan and CVE-yyyy by another is one finding | `backend/tests/test_dedupe_rules.py`, one test per rule, plus the three cross-engine fixtures closing check 1 runs; `test_findings_identity.py` and the neighbouring suites (63 tests) still pass |
| 0.5 Taxonomies as data | `aa919b9` | `catalog/taxonomies/` holds CWE, the CWE Top 25 for 2025, OWASP Top 10:2025, the OWASP API Security Top 10 for 2023 and ASVS 5.0.0, each with its source and the day it was read. `deterministic/taxonomy.py` reads them; the registry refuses a weakness naming a CWE no file holds, and a tree with no readable taxonomy. The coverage matrix gains the CWE its row is built from, with its Top 25 rank where it has one | `backend/tests/test_taxonomies.py` (5 tests), `test_generate_coverage_matrix.py`, and `python scripts/generate_coverage_matrix.py --check` exit 0 against the regenerated `docs/security.md` |
| 0.6 The state bar, enforced | `bc0aba5` | `FIXTURE_KINDS` gains `fixed` (the positive tree with the problem corrected, on which the check must stay quiet) and `near_miss` (a tree that looks like the problem and is not). `test_catalog_promotion.py` refuses `integrated`, `functionally_verified` and `supported` without all four kinds on disk and without a scan record under `docs/records/` naming the capability. The five `supported` checks got both new trees and were re-run against all four kinds with the pinned engines; none was demoted | `backend/tests/test_catalog_promotion.py`; the scans and their counts in `docs/records/live-runs/2026-12-10-step-zero-promotion-scans.md`; the matrix names the five as re-proved |
| 0.7 The vocabulary closes | `02b8b8f` | `catalog/languages.json` names `text`, `toml`, `dockerfile` and the `any` sentinel; the registry refuses a record token the vocabulary does not name and a tree with no readable vocabulary; the language reader moved to `deterministic/vocabulary.py`, which removed one pinned boundary exception rather than adding one | 120 tests across the affected modules, including `test_language_vocabulary.py`, `test_check_folder_rules.py` and `test_backend_boundaries.py` with `COUNT_B_SIZE` lowered 3 to 2 |

## The steps that did not land

None. All seven landed with the check that proves each, and nothing in the step is half-done anywhere in the tree:
nothing was left uncommitted, and no step was started and abandoned.

The commit hashes in the table above are the ones on main. Step 0.1's commit was rewritten before the merge: the review
removed columns from it and migration 0031 was edited in place rather than added to, which amends the commit that
carries it. `e4b91a2` was that commit's first hash and never reached main; `42c7ece` is the commit that carries the
migration as it stands, and its message still says "and add coverage rows" because the message was kept from the first
cut. Every other hash in this record is an ancestor of main, checked one by one against the merged branch.

## The closing checks re-run at step zero

Checks 1, 3, 4, 5 and 6 are the ones the plan re-runs here (section 6). Each result below is what ran on `74e6f06`.

| Check | Result | Evidence |
|---|---|---|
| 1. The three cross-engine fixtures pass, each producing two observations and one finding that keeps both observation ids | pass | `backend/tests/test_dedupe_rules.py::test_a_cross_engine_fixture_is_two_observations_and_one_finding`, parametrised over configuration, dependency and secret, each asserting one cluster and both observation ids |
| 2. Every capability that ran has a coverage row, a deliberately removed binary produces `failed`, and the report says the check did not run | partly met | The rows are written per check per target into `coverage_records` and a check that did not run carries its own state with the reason (`test_coverage_rows.py`). The end-to-end case - a binary removed from the sandbox and the report read back - was not run: it needs the sandbox this pass could not build. The plan runs this check at the close of 5.3, not at step zero |
| 3. Every record in an earned state has all four fixture kinds, and the promotion check refuses an earned state without a real scan, a fixed fixture and a near-miss fixture. An earned state is one above `implemented`: `integrated`, `functionally_verified` or `supported`. `implemented` and below make no claim to have been proved, so the bar does not reach them, and applying it there would mean a fixed tree and a near miss for every implemented record, fifty trees that prove nothing | pass | `FIXTURE_KINDS` holds `fixed` and `near_miss`; `test_catalog_promotion.py::test_an_earned_state_needs_a_scan_a_fix_and_a_near_miss` and `::test_the_fixture_kinds_the_bar_needs_are_declared`, on `bc0aba5` |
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
success were skipped because the `changes` job did not ask for them on that change: it sets each expensive job's
condition from the paths the change touches, and a job whose condition is false is skipped, not run. Skipped is recorded
here as skipped rather than counted as green.

## What this pass did not verify

- `ci-required` on the last commit of the branch: the run is triggered by the push and its result is not in this record.
- The pipeline tests that need `bubblewrap` skip in the sandbox this pass ran in. They are exercised by CI and by
  nothing else here.
- The phase 1 to 4 close-out reads the merge commits and their checks. It does not re-verify the proof each of those
  phases claimed at the time; their own records, where they exist, are the evidence for that.

Steps 0.1 and 0.3 were revised after review, before any merge, and the commits above are the first cut of each: the
columns and the coverage table described in them were reduced to what the schema could not already answer. What the
revision removed and why is the section below.

## What the seam added, column by column

Step 0.1's failure condition is "a column duplicates something already on the record", which cannot be judged from a
summary, so the columns are named here. Both records existed before this step: nothing was created for observations,
findings or occurrences, and the step added two columns to one of them.

| Table | Columns added | Why they are not already there |
|---|---|---|
| `observations` | `capability_id`, `rule_fingerprint` | An observation carried `rule_id`, which names the rule but not the capability that ships it: the registry resolved rule to check in code, so nothing in SQL could join a row to the check that produced it. `rule_fingerprint` is the digest of the rule as it was when the row was made, which is how an engine's rule edit is visible on the row it changed and how an alias collapse survives it |
| `findings` | none | The CWE, the declared severity and the remediation are the weakness record's, reachable through `weakness_id`, and the per-run assessed severity is `risk_assessments.severity`. A copy on the finding would be a second answer to a question the catalogue and the assessment already answer |
| `finding_occurrences` | none | The evidence behind an occurrence is rows in `finding_evidence`, written with the provenance the publish step recorded. A denormalised array of the same entries would be a copy that drifts from the rows it copies |
| `coverage_records` | `target` (step 0.3) | The record could say what a check concluded but not what it was pointed at. A tree scanner is pointed at the snapshot and writes `.`; a lockfile reader is pointed at each lockfile and writes one row for each |

Seven columns that the first cut of this step added are gone, and this is the record of it: `observations.rule_version`,
`observations.identity`, `observations.payload_digest`, `findings.cwe_id`, `findings.severity`,
`findings.remediation` and the `finding_occurrences.observations` array. Every one of them was reachable by a join and
none was new information. A second table, `coverage_rows`, went with them: it held the same grain as `coverage_records`
with four states where the record has six, and a mapping between the two vocabularies to bridge them. The gain it
carried - a lockfile reader that read several lockfiles and failed on one - is the `target` column instead, which is one
word of new information rather than a second table.

Migration 0031 was edited in place rather than added to. Nothing on this branch is merged and no database outside it has
run the migration, so a 0031 that creates `coverage_rows` and a 0032 that drops it would leave the history describing a
design that never shipped.

## One vocabulary, six states, and what a target is

`coverage_records` has held six states since long before this phase: `executed`, `skipped`, `unsupported`,
`not_applicable`, `failed` and `budget_limited`. The rows this step writes carry those six unchanged. There is no second
vocabulary and no mapping: a record's state is the row's state, and the only thing the per-target case narrows is the
state of a target the tool did not read, which is `skipped` with the reason naming the target rather than a silent pass.
A `budget_limited` run says so on its rows, which a four-state row could not have done without inventing a sixth word.

A target is what the check was pointed at, not every file it opened. A tree scanner's target is the snapshot, written
`.`; a tool that reads named files has one target per file. The unique key is `(run_id, scope_id, check_id, target)`, so
one check per target is one row. A check that did not run is one row against the snapshot with its own verdict and
counts, and so is a reader that read every target it was pointed at: the split into targets happens only where a target
went unread, which is the one thing the record could not otherwise say. The report still reads one record per check, built in memory by `compute_coverage`; the
rows are what a query reads to ask what a check was pointed at and whether it read it.
