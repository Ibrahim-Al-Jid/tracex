# Three security defects passed CI because two tool tests never ran

7 December 2026. Nothing failed. That is the finding.

## What was green and what was true

Two pull requests added gitleaks and trivy to the worker image and wired them end to end, with tests that run a real binary against a fixture and assert what reaches the report. In every CI run those tests skipped, because the binary was not installed in the job. The work looked finished and was reviewed as finished.

Three defects were behind the skips, each of which would have left the security scan doing nothing in production:

- both secrets capabilities declared `"languages": ["any"]`, a token the planner did not implement, so the check applied to no file on any snapshot;
- the dispatcher asked a gitleaks report for `errors` before the normaliser saw it, and gitleaks writes a JSON array, so every run ended `ToolFailure invalid_output`;
- trivy's definition named `/work/rules/misconfiguration/.trivyignore` while the dispatcher binds `rules/<pack>` at `/work/rules`, so trivy died in 45 ms on a file that was not there.

Each had a test that would have failed on it. None of those tests had ever executed.

## Why the existing gate did not catch it

The gate existed and it worked. Every backend shard installs Semgrep and OSV-Scanner, runs `pytest -rs`, and fails the job when a skip names a missing tool: `scripts/check_skips.py` decides that by matching the skip's reason against a hand-written regex of tool names. That regex was written before gitleaks and trivy existed. A skip for either fell through to the "other" bucket, was counted, and the job stayed green.

A guard that enumerates by hand is the part that goes stale, and it goes stale silently, in the direction of passing.

## What replaces it

`tool-e2e` in `ci.yml`. It installs every pinned analyzer binary at the digest in the tool definitions and the worker image, asks each one its version so a stale cache cannot pass as the pinned tool, runs the test files that ask for a real binary, and fails when one of them skipped. The list of test files is read from the tests themselves (`needs_tools`, `importorskip`, `shutil.which`), so a new tool's tests join the job without anyone editing it.

A skip in that job must name a credential to be allowed. The allowed ones are printed in the job log and the job summary with the credential each one wanted, so a live test that has not run in months is visible rather than merely permitted. Everything else fails, which means a fifth tool nobody pins is caught without anyone adding its name to a list.

## What it costs, and the cheaper shape that was rejected

About 10 minutes per pull request and per push to main: 8m33s of tests (312 tests across the 16 files that ask for a real binary) plus roughly 90 seconds of setup. The tarballs and the Semgrep virtualenv are cached on the exact pinned versions, so the install is close to free after the first run.

The cheaper alternative is to install gitleaks and trivy in the four shards from the same cache and add them to `scripts/check_skips.py`'s list: about 15 seconds per shard, and no extra tests, because the shards already collect those tests and currently skip them. It was rejected because the install would then be a hand-written list of tools in the workflow, which is the same shape as the bug this record is about. Ten minutes for one job that enumerates nothing by hand is the cheaper trade.

## What is still hand-written

The four digests in the job are written once per tool rather than read from `catalog/tools/*.json`. Each binary is asked its version at run time, so a wrong digest fails the job instead of passing quietly, but a bumped tool would leave CI scanning with the old binary while the image ships the new one. Generating the install from the tool definitions removes the last list.

## Verified while writing this

The three registry failures a teammate reported as a harness artefact are exactly that: `backend/tests/test_registry_equality.py` and `backend/tests/test_registry_manifests.py` pass 16 of 16 on a clean `main` checkout and 16 of 16 on her branch when `PYTHONPATH` points at that checkout's own `backend/src`. A bare `pytest` picks up a stale `.pth` from a virtualenv and imports another tree's source, which is a reason to distrust a local run that does not name its own tree, not a reason to distrust the branch.
