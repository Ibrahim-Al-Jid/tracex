# Skips in a green run, and what guards them (9 December 2026)

A skipped test is not a passed test. This page records every skip in one full green run, how each one is classified, and
which test pins each part of the three scripts and helpers that deal with skips. It is a record of one run, not a
promise about every run.

## The run

Branch `be-04-stage2-rana-v2` at `8093161` (the docs commit after it changes no test): the whole backend suite, split into 16 shards with
`TRACEX_TEST_SHARD=n/16 python -m pytest tests -q -rs`, run from `backend/`. Python 3.12, PostgreSQL 16.2, semgrep
1.187.0, osv-scanner 2.7.1, gitleaks 8.30.1 and trivy 0.77.0 installed from the pins in `.github/workflows/ci.yml`.
Collected 2372, passed 2349, failed 0, skipped 23, every one of the 16 shards exit 0. Run locally, not in hosted CI: no
hosted CI run exists for this branch, and that bar is NOT RUN here.

## The 23 skips

The 23 `SKIPPED` lines were joined into one file and read by both scripts.

| Test file and line | Skips | Reason | `report_skips.py` class | `check_skips.py` class |
|---|---|---|---|---|
| `test_model_gateway_live.py:70` | 12 | `TRACEX_TEST_{ANTHROPIC,GEMINI,OPENAI,OPENROUTER}_API_KEY is not set`, three per provider | credential | credential |
| `test_model_catalogue_live.py:38` | 4 | the same four keys, one each | credential | credential |
| `test_github_live.py:33, 43, 55` | 3 | live GitHub credentials not set | credential | credential |
| `test_sec004_live.py:42` | 1 | `TRACEX_TEST_OPENROUTER_API_KEY is not set` | credential | credential |
| `test_r16_live_opt_in_scan.py:83` | 1 | `TRACEX_TEST_<PROVIDER>_API_KEY is not set` | credential | credential |
| `test_aws_secret_store_live.py:37` | 1 | `TRACEX_TEST_AWS_SECRET_PREFIX is not set` | credential | credential |
| `test_github_intake_live.py:52` | 1 | needs `TRACEX_LIVE_GITHUB_APP_ID`, `TRACEX_LIVE_GITHUB_INSTALLATION_ID` and `TRACEX_LIVE_GITHUB_KEY_FILE` | credential | credential |

Measured on `25f7ff0`, both unpiped, over that run's 23 `SKIPPED` lines: `python scripts/report_skips.py <file>` exit 0,
credential 23, platform 0, version 0, tool 0, unexplained 0. `python scripts/check_skips.py <file>` exit 0, "skipped: 23
(credential 22, tool 0, other 1)". Both scripts are byte-identical at `8093161` and `25f7ff0` (only the pinning test in
`test_report_skips.py` changed between them), so the readings hold for the run's own head too.

Two things followed from that. No skip in this run was for a missing tool, so the run did execute the semgrep,
osv-scanner and sandbox tests. And the gate and the report disagreed about one skip: `test_github_intake_live.py:52`,
whose reason needs `TRACEX_LIVE_GITHUB_APP_ID`, `TRACEX_LIVE_GITHUB_INSTALLATION_ID` and
`TRACEX_LIVE_GITHUB_KEY_FILE`. The cause was a second, hand-written credential pattern in `check_skips.py`, holding
`API_KEY`, `credentials`, `AWS_REGION`, `SECRET_PREFIX` and `is not set`, none of which is in that reason, so the gate
filed it under "other" and passed it. `report_skips.py` had the right class, because the reason names values the
environment has to be given.

## The gate change

The gate no longer keeps a pattern list. `scripts/check_skips.py` loads `scripts/report_skips.py` and asks it for the
class of every reason, so one classifier serves both scripts and a reason cannot be read two ways. A `tool` class still
fails the job; credential, platform, version and unexplained are counted and pass, the last three as "other" on the
gate's line, which is how the gate counted them before. The next section makes `unexplained` fail too.

| | `python scripts/check_skips.py` on the 23 skips | `python scripts/report_skips.py` on the same file |
|---|---|---|
| before, on `25f7ff0` | exit 0, "skipped: 23 (credential 22, tool 0, other 1)" | exit 0, credential 23, tool 0, unexplained 0, total 23 |
| after, on `7a4cc5f` | exit 0, "skipped: 23 (credential 23, tool 0, other 0)" | exit 0, credential 23, tool 0, unexplained 0, total 23 |

All four readings are the same 23 `SKIPPED` lines, the ones from the run above; only the scripts changed. The total is 23
in every one of them, and the gate's "other" is 0 after the change because every reason in that set is a credential.

One limit of this, stated rather than left out. The gate reads the report's class order, which tests credential first and
platform and version before tool, so a reason naming both a host property and a tool is classed as the host property and
passes; no reason in the tree names both. The other limit this change left, a reason matching no class being counted and
passed, is what the next section closes.

## Failing on unexplained

A reason nothing classifies is now a failure too. It was the hole left by the change above: `unexplained` was counted and
passed, so a fifth tool whose wording no pattern names would still have gone quiet, which is the shape
[the 7 December CI record](../records/ci-failures/2026-12-07-tool-tests-that-never-ran.md) names. The rule is in
`scripts/check_skips.py`: `tool` and `unexplained` fail the shard, `credential` passes, and platform and version pass as
properties of the host.

Measured unpiped, on the same two files before and after:

| file | before, on `c64468a` | after, on the head of `be-04-check-skips-rana` |
|---|---|---|
| the 23 `SKIPPED` lines of the green run | exit 0, "skipped: 23 (credential 23, tool 0, other 0)" | exit 0, "skipped: 23 (credential 23, tool 0, other 0, unexplained 0)" |
| one unexplained and one platform reason | exit 0, "skipped: 2 (credential 0, tool 0, other 2)" | exit 1, "skipped: 2 (credential 0, tool 0, other 1, unexplained 1)" plus "UNEXPLAINED SKIP: SKIPPED [1] <file>:5: the fixture server was not reachable in time" |

The second file is two lines: `SKIPPED [1] <file>:5: the fixture server was not reachable in time`, which nothing
classifies, and `SKIPPED [1] <file>:9: requires Linux and a POSIX shell`, which is a platform reason and still passes.
That is why "other" is 1 on that line and only the unexplained one is printed as a failing skip.

Why this cannot turn a green run red today: the green run has 0 unexplained skips, in the table at the top of this page
and in `report_skips.py`'s own count over the same file (unexplained 0 of 23). The rule only bites on a reason nobody has
classified, which is the case it exists for.

The printed line changed shape to carry it: "other" is platform and version only, and `unexplained` has its own count, so
a failing shard's line says which of the two failing classes fired, and every unexplained line is printed with its
reason.

## What pins the skip handling

| Part | Test (file) | What it asserts |
|---|---|---|
| The gate fails a missing tool | `test_a_missing_tool_fails` (`test_check_skips.py`) | `check_skips` exits 1 for a reason naming semgrep and bubblewrap, and for one naming osv-scanner |
| The gate lets credential skips through | `test_credential_skips_pass`, `test_a_tool_and_key_skip_is_a_credential_skip` (`test_check_skips.py`) | exit 0 for key and credential reasons, and for a reason that names a key and a tool |
| The gate on no skips or a missing file | `test_no_skips_and_an_unreadable_file` (`test_check_skips.py`) | exit 0 for an empty list, exit 2 for a file that is not there |
| A skip reason names only what is missing | `test_the_tool_root_being_absent_blames_the_root_and_the_binary`, `test_a_missing_binary_in_a_root_that_exists_blames_only_the_binary`, `test_two_missing_binaries_are_both_named`, `test_bubblewrap_absent_is_named_alone`, `test_nothing_missing_is_no_reason_at_all` (`test_tool_requirements.py`) | the text `tool_reason` returns for each of the three cases, and an empty string when nothing is missing |
| A live test names its credential first | `test_a_live_test_names_its_credential_first_and_never_the_tools` (`test_tool_requirements.py`) | `live_reason(None, ...)` equals `TRACEX_TEST_OPENROUTER_API_KEY is not set`; with a value present it is `""` |
| A rewritten reason still trips the gate | `test_the_skip_gate_still_classifies_every_reason_as_a_tool_skip`, `test_the_skip_gate_still_treats_the_live_reason_as_a_credential`, `test_the_default_root_is_the_one_the_gate_matches` (`test_tool_requirements.py`) | `check_skips.classify` and `report_skips.classify` both return `tool` for each helper reason, and `credential` for the live one |
| The report classes | `test_each_class_is_recognised`, `test_a_key_and_a_tool_in_one_reason_is_a_credential_skip`, `test_a_reason_nothing_matches_stays_unexplained_and_prints_its_text` (`test_report_skips.py`) | one reason per class, credential tested before tool, and an unmatched reason stays `unexplained` with its text printed |
| The two classifiers cannot differ | `test_the_report_and_the_gate_classify_every_reason_the_same_way` (`test_report_skips.py`) | over 8 reasons from the green run, no reason classifies differently in the two scripts, and the `TRACEX_LIVE_GITHUB_*` reason is a credential in both |
| The gate reads the report's classes and keeps no list of its own | `test_the_gate_uses_the_reports_class_and_no_list_of_its_own` (`test_check_skips.py`) | exit 0 and "credential 1, tool 0, other 0" for the `TRACEX_LIVE_GITHUB_*` reason; exit 1 for "trivy is not installed", which the gate's old list did not name; exit 0 and "other 1" for a platform reason |
| An unclassified reason fails the gate | `test_a_reason_nobody_has_classed_fails_the_gate` (`test_check_skips.py`) | exit 1 for a reason nothing matches, where it exited 0 before the rule; "unexplained 2" on the line, and the reason printed as `UNEXPLAINED SKIP` |
| The report counts honestly | `test_the_count_in_brackets_is_the_number_of_tests`, `test_three_of_four_shard_lists_names_the_missing_one`, `test_four_of_four_says_nothing_is_missing`, `test_without_expect_the_count_is_not_claimed` (`test_report_skips.py`) | `[3]` counts as 3 tests, "3 of 4 shard list(s) (missing: 3)", no "missing" at 4 of 4, and "count not checked (no --expect)" without the flag |

Run on `8093161`: `python -m pytest tests/test_report_skips.py tests/test_tool_requirements.py tests/test_check_skips.py -q`,
28 passed, 0 failed, 0 skipped (27 before the pinning test above was added). Run on `0c316a7`, with the gate and the
report changed: the same three files, 29 passed, 0 failed, 0 skipped. Run on the head of `be-04-check-skips-rana`, with
`unexplained` made a failing class: the same three files, 30 passed, 0 failed, 0 skipped.

## Not covered by a new test

The 4.04 brief asked for focused tests for each corrected bug and each invariant this stage introduces. No test file was
added in this pass (three tests were added to existing files, the pinning test above, the gate's class test and the
unexplained-reason test in `test_check_skips.py`), by instruction: the three guards above are the existing cover, and
this table is the mapping.
