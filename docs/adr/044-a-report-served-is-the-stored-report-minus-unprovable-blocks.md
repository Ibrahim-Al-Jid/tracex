# ADR-044: A report served now is the stored report minus the blocks it cannot prove

Status: **accepted** (8 Dec 2026). This amends the export part of ADR-029 and the storage part of ADR-043; neither record
is rewritten, because they record what was true when they were written.

## Context
A published report is immutable and its integrity check is the digest of the stored body, so nothing may rewrite a row.
ADR-043 stores a masked code block inside that body, and the masking it describes has since been tightened: a value that
spans several lines could be cut by the five-line window, and the half that stayed inside the window was stored. A body
written before that tightening carries a block whose masking cannot be proved after the fact.

There were three ways to answer it, and two of them are wrong. Rewriting the row breaks the digest that the report
route checks and the promise that an old report is what was published. Serving the block as it stands ships a value that
may be a secret. Serving the report without the block, and saying so, keeps the row and the reader's trust.

## Decision
- **A projection, not a rewrite.** `load_report` returns the stored body unchanged when every block in it carries
  `redaction_version` equal to `SNIPPET_REDACTION_VERSION` (`whole-file-1`, `modules/reviews/snippets.py`). A block
  without that field, or with an older one, is replaced in the served body by `snippet: null` and
  `snippet_status: "redaction_unverified"`, and one limitation line is appended saying older code blocks were withheld
  and a new review will show them. The stored row is untouched, and the digest it is checked against is unchanged.
- **Both digests, always.** The export document is `tracex-export-5` (it was `tracex-export-4`; see the amendment to ADR-029 dated 21 December 2026) and carries `report_digest`, the stored row's digest,
  the one the integrity check verified, and `report_projection_digest`, the digest of the body actually served. They are
  equal unless a block was withheld. A consumer that verifies a document against its bytes uses the second; a consumer
  that wants to name the stored row uses the first.
- **The number changes because the meaning did.** Under `tracex-export-3`, `report` was the stored body verbatim. It is
  now the public projection, so a consumer that keys on the format number has to be able to tell the two apart.
- **Masking moved to the whole file.** `read_snippet` masks the file's text before it cuts the window, and when masking
  changes the line count, which is how a multiline value shows itself, the block is refused with
  `redaction_unverified` rather than stored half-masked.

## Consequences
- An old report shows fewer blocks than it did, and its limitations say why. Its row, its digest and its audit trail are
  unchanged.
- A consumer of `tracex-export-3` that checked `sha256(report)` against `report_digest` must move to
  `report_projection_digest`; the format number tells it that it must.
- The report route, the JSON export and the PDF all serve the same projection, so a report and its export still cannot
  disagree with each other, which was ADR-029's point.
- A scan whose snippets were all written under the current masking serves its stored body byte for byte, and pays one
  `json.loads` per request for the check.

## Amendment 2026-12-21: the served body can now differ from the stored one for a second reason

A body published before report-4 carries neither `declared` nor `observed`, and the served copy says so in one derived
limitation. That is the same rule as the withheld snippet: the row is what was published, the served bytes are that
minus what cannot be shown, and the export names both digests. `EXPORT_FORMAT` moves to `tracex-export-5` for it, and the
consumers that assert the format moved in the same commit.
