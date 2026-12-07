<!-- docs-paths: historical — a dated record of what happened; the paths it names are the ones that existed when it was written. -->

# Live run: a finding's code block, stored in the report body and printed in the PDF (2026-12-07)

- Run on the local harness, not in CI: the API app, a real Postgres, the worker, and Semgrep 1.187.0 in the bubblewrap
  sandbox.
- Tree: branch head `56185eb5`, the head as it stood before it was rebased. The scan ran on that tree. The same patch
  was then replayed onto `7203409f` as `9e66f749` - the rebase resolved no conflict and changed no content - and that
  head merged as `56c60004`. The two commits under test are `e6871928`, which publishes inside the snapshot's lifetime
  so a finding keeps its block, and `5bc7467d`, which proves a real scan keeps it in the stored report.
- Target: `rules/configuration/fixtures/positive/app.js`, 313 bytes.
- Route: ingest, upload, finalize, scan, worker, report, then `GET /v1/projects/{id}/scans/{id}/report.pdf`.
- Scan: `d19abd7f-9170-4db5-bc68-5ab32c2cd854`.

## What the report said

| Fact | Value |
| --- | --- |
| stored body, `snippet_status` | `shown` |
| stored body, `snippet.verification` | `digest_verified` |
| printed lead line | `Code: app.js lines 2-5 digest-verified against the scan` |
| printed block | the four stored lines with their gutter numbers, the offending line marked |

On the same target before the fix, the report's limitations carried `code blocks: 1 finding(s) show no block
(file_missing)` and no block was printed. That line is what the fix removes: the block was read from a snapshot that had
already been cleaned up, so every real scan showed no block while the in-process tests passed.

## What this proves

- One real scan, through the whole route, produces a stored `report-3` whose finding carries a block, that block says
  `digest_verified`, and the exported PDF prints it with its line numbers and the offending line marked. Nothing in that
  sentence is asserted in process: the report body is read from the database and the PDF is the one the route returned.
- The test that asserts the same three facts in the tree, `test_a_real_scan_keeps_the_code_block_in_the_stored_report` in
  `backend/tests/test_pipeline_e2e.py`, ran in run 47786087827, job `tool-e2e (1)`, on head `9e66f749`. That job's guard
  fails it outright if a SKIPPED line names anything other than a missing credential, so the test running there is
  proved by the guard rather than by reading its own output.

## What this does not prove

- Any scan that is not this fixture, a multi-file snapshot first: one file, one finding, one block.
- A block that meets the 20,000-character budget. `size_cap` and the worst-severity-first spending exist in the
  in-process tests (`backend/tests/test_snippets.py`) and no recorded run reached the cap.
- A masked secret inside a block. The masking is the product's redaction, proved for the shapes it knows, and no
  recorded run has a secret inside a block at all.
