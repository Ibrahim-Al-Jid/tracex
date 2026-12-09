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
| `test_github_intake_live.py:52` | 1 | needs `TRACEX_LIVE_GITHUB_APP_ID`, `TRACEX_LIVE_GITHUB_INSTALLATION_ID` and `TRACEX_LIVE_GITHUB_KEY_FILE` | credential | other |

Measured, both unpiped: `python scripts/report_skips.py <file>` exit 0, credential 23, platform 0, version 0, tool 0,
unexplained 0. `python scripts/check_skips.py <file>` exit 0, "skipped: 23 (credential 22, tool 0, other 1)".

Two things follow. No skip in this run was for a missing tool, so the run did execute the semgrep, osv-scanner and
sandbox tests. And the gate and the report disagree about one skip: `test_github_intake_live.py:52`, whose reason needs
`TRACEX_LIVE_GITHUB_APP_ID`, `TRACEX_LIVE_GITHUB_INSTALLATION_ID` and `TRACEX_LIVE_GITHUB_KEY_FILE`. `check_skips.py`
files it under "other" (it prints "credential 22, tool 0, other 1") and passes. The cause is a stale hand-written list in
`check_skips.py`: its credential pattern holds `API_KEY`, `credentials`, `AWS_REGION`, `SECRET_PREFIX` and `is not set`,
and none of them is in that reason. `report_skips.py` is the right classifier here, since the reason names values the
environment has to be given. This is the shape described in
[the 7 December CI record](../records/ci-failures/2026-12-07-tool-tests-that-never-ran.md). `check_skips.py` is a gate and
is unchanged. The disagreement is pinned by
`test_the_report_and_the_gate_differ_on_exactly_one_known_reason` in `test_report_skips.py`, which fails if a second
reason starts to differ or this one stops differing. The fix to `check_skips.py` is a named item on the BE-CLEAN list,
with this page and that test as its evidence.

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
| The two classifiers differ on one known reason | `test_the_report_and_the_gate_differ_on_exactly_one_known_reason` (`test_report_skips.py`) | over 8 reasons from the green run, the set where `report_skips.classify` and `check_skips.classify` differ equals exactly the `TRACEX_LIVE_GITHUB_*` reason: credential by the report, other by the gate |
| The report counts honestly | `test_the_count_in_brackets_is_the_number_of_tests`, `test_three_of_four_shard_lists_names_the_missing_one`, `test_four_of_four_says_nothing_is_missing`, `test_without_expect_the_count_is_not_claimed` (`test_report_skips.py`) | `[3]` counts as 3 tests, "3 of 4 shard list(s) (missing: 3)", no "missing" at 4 of 4, and "count not checked (no --expect)" without the flag |

Run on `8093161`: `python -m pytest tests/test_report_skips.py tests/test_tool_requirements.py tests/test_check_skips.py -q`,
28 passed, 0 failed, 0 skipped (27 before the pinning test above was added).

## Not covered by a new test

The 4.04 brief asked for focused tests for each corrected bug and each invariant this stage introduces. No test file was
added in this pass (one test was added to an existing file, the pinning test above), by instruction: the three guards above are the existing cover, and this table is the mapping.
