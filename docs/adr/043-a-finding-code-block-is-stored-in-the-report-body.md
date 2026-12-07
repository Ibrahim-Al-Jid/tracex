# ADR-043: A finding's code block is stored in the report body

Status: **accepted** (7 Dec 2026). The shape it produces is `report-3`, described in ADR-029's contract; this record is
the decision behind it, not the schema. What proves it is recorded in
[the live run](../records/live-runs/2026-12-07-report-code-block.md).

## Context
A finding said where the problem was, a path and a line, and nothing about what the line said. A reader had to open the
repository at the right version to see it, and the report is a record of a scan: the scan read bytes that the repository
no longer holds once anyone commits.

Two ways to show the code. Read it when the report is rendered, or read it once at publish and store it.

Reading at render time makes the report a function of the repository today: one stored report prints different code
tomorrow, and a scan of an old version prints code it never scanned. That is the wrong code, silently, which is worse
than no code at all. It also puts a source read on the render path, so every page view and every PDF generation needs
storage access and a version lookup.

## Options considered
1. **Read the block at render time from the artifact version.** Rejected: the report and its PDF stop being pure
   functions of the stored body, and an old report shows code the scan did not read.
2. **Return the block from the findings API and let each client render it.** Rejected for the report: the PDF is built
   server-side from the body, and a body without the block cannot print one. The findings API and the evidence explorer
   still return locators and digests and no source text, which is why the finding page shows no code.
3. **Store the block in the report body at publish, masked and proved.** Chosen.

## Decision
- **Five lines, by line number.** The offending range widened by two lines each side, clamped to the file, so a finding
  at line 1 shows three lines rather than a negative number (`SNIPPET_CONTEXT_LINES = 2` in
  `modules/reviews/snippets.py`). Each line carries its number, and the offending line or range is marked.
- **Masked before storing.** Every line passes `redact_shapes`, the redaction the rest of the product uses (ADR-033):
  known secret shapes, credentials inside URLs, auth scheme values and assigned values are replaced, and the block
  records how many lines were masked. The masking runs before storage, not at render, so the stored body never holds a
  value it caught, and there is one place to change it.
- **Proved or absent.** A block is kept only when the file's bytes now hash to the digest the scan recorded for that
  file, which is what makes the block the code that was scanned rather than the code the repository holds today. Every
  other outcome is named rather than papered over: `file_missing`, `digest_mismatch`, `not_text`, `outside_snapshot`,
  `unreadable`, `no_line_locator`, `size_cap`. A finding with no block carries `snippet_status` saying which, and the
  report's limitations carry one line with the counts per reason.
- **One budget for the report, not per finding.** 20,000 characters across all blocks (`SNIPPET_CHARS_PER_REPORT`),
  spent worst severity first (`critical`, `high`, `medium`, `low`, `info`), so a report that cannot hold every block
  keeps the ones that matter and says how many it left out.
- **A renderer can say the block was proved.** The stored block carries `verification: "digest_verified"`, and the PDF
  prints a block only when that field says so. A renderer that shows a block without it is showing a claim it cannot
  support.
- **Nothing about the shape is decided here.** Path, line range, digest, masked count and the per-line fields are
  ADR-029's `report-3` contract.

## What is not proved yet

<!-- docs-paths: historical -->
The block is proved for one fixture, by a recorded run, and not for everything it can meet. Proved: scan
`d19abd7f-9170-4db5-bc68-5ab32c2cd854`, a real scan on the fixed tree through ingest, upload, finalize, scan, worker and
report, Semgrep 1.187.0 in the bubblewrap sandbox on `rules/configuration/fixtures/positive/app.js` at 313 bytes,
exported through `/report.pdf`; stored body `snippet_status` `shown` and `verification` `digest_verified`; printed page
reads `Code: app.js lines 2-5 digest-verified against the scan` with the four stored lines, gutter numbers and the
offending line marked; and on the same target before the fix, `code blocks: 1 finding(s) show no block (file_missing)`.
The record is [2026-12-07-report-code-block](../records/live-runs/2026-12-07-report-code-block.md). The test
`test_a_real_scan_keeps_the_code_block_in_the_stored_report` ran in run 47786087827, job `tool-e2e (1)`, proved by the
skip guard, head `9e66f749`, merged `56c60004`.

Not proved by a recorded run: any scan that is not this fixture, a multi-file snapshot first; a block meeting the
20,000-character budget, where `size_cap` and worst-first exist only in in-process tests; and a masked secret inside a
block - masking is proved for known shapes, and a credential in a shape the masker does not recognise is stored as
written in a body that now holds source text.

That last one is a product statement, not a docs caveat. The report body now stores source text, so an unrecognised
credential shape ends up in a document a user downloads. It does not block the change - the report is scoped to the scan
owner and retention is 48 hours - but a reader of this decision should know it.

## Consequences
- A report body now holds source text, so anything that treats the body as free of it has to know: an export, a log, a
  model request. The findings API and the evidence explorer are unchanged and still return no source text.
- Reports are larger, bounded by the 20,000-character budget and spent worst first.
- An old report keeps the code it scanned after the file changes, which is the point, and it cannot be made to show
  newer code without a new scan.
- The block lives and dies with the report body, so the retention and purge rules for reports (ADR-019, ADR-027) now
  cover source text too. `reports` is in the purge list already, so this needs no new mechanism.
- A scan whose snapshot was cleaned up before publish shows no blocks, and the limitations say so rather than the report
  showing nothing and explaining nothing.
