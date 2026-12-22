# ADR-029: Status, report and export contracts

Status: accepted. Phase 1.1 A6 (TRX-05). No schema change: it uses the existing `stage_runs` and `reports` tables.

## Context
The spike showed the raw run state (`preparing`, `validating`, `publishing` ...), stage rows that only appeared at publish, no
reason for a failure, and a cancelled run whose stages looked unchanged. The export was recomputed from live tables in a
different shape than the report, so the two could disagree, and a later change to a row could change an old export.

## Decision
**One public state, in one place** (`modules/reviews/status.py`). A customer sees `queued`, `running`, `completed`, `partial`,
`failed` or `cancelled`. The internal `preparing`, `validating` and `publishing` are `running`; an unknown stored value shows as
`failed`, never as itself. Get scan, list scans, status, the findings page (`scan_state`), report and export all use it.

**Five stages, visible from the start** (three when this ADR was accepted; D5 added `specialist_analysis` and `validation`, ADR-031). `ingest`, `static_analysis`, `specialist_analysis`, `validation`, `report`, each `queued`, `running`, `completed`,
`skipped`, `failed` or `cancelled`. The rows are created `queued` when the scan is created. The worker moves them in short
fenced transactions (lease check, then the cancel check that locks the run row). A failed stage carries a reason code, every
later stage is `skipped` with `upstream_failed`, and a cancelled run (API or worker) cancels every stage that is not finished.
`static_analysis` is `skipped` with `no_applicable_files` when no capability applies to any file. A run started before this
change gets its queued rows when the worker picks it up.

**Safe messages are an allowlist.** Messages are keyed by run state, stage state and reason code. A reason that is not in the
list is stored and shown as `internal_error`. Exception text, tool output and paths are logged on the server and never stored
in `stage_runs.reason` or returned. Codes: `no_applicable_files`, `upstream_failed`, `artifact_digest_mismatch`,
`archive_rejected`, `tool_timeout`, `tool_resource_limit`, `tool_unavailable`, `tool_failed`, `ordinal_conflict`, `internal_error`.

**The stored report is the only source.** Report `report-3` (stored `schema_version` 3) is written once in the publish
transaction and holds everything: status, scopes, coverage (counts and records), findings with their evidence entries (locator,
digest, source kind), risk fields, `needs_review`, `suggested_resolution` from the weakness record, limitations and the code
index summary. It also carries `artifact_version_id`, the source version the run read (added with the web UX contract
work): the normalized digest is not a substitute, because inventory rows are keyed by artifact version and two uploads can
normalize to the same digest. `report-3` adds the code block each finding shows: `snippet` (the offending line and two
each side, numbered, secrets masked, with the file's digest and `verification: "digest_verified"`) and `snippet_status`
(`shown`, or why not: `digest_mismatch`, `file_missing`, `not_text`, `outside_snapshot`, `unreadable`, `no_line_locator`,
`size_cap`). A block is stored only when the code still hashes to the digest the scan recorded for that file, so an old
report shows the code it scanned and never the code the repository holds today; a block that cannot be proved is absent
and named in the limitations instead. A `report-2` body carries neither key and renders without blocks. The named
inapplicable checks are carried over from `report-0` as `not_applicable` (`check_id`, `reason`), derived
from the same coverage records, so a consumer that only wants to know what was not checked does not have to filter the full
coverage list. `GET .../export` returns `{format: "tracex-export-3", report_digest, report}` where `report` is that stored body
as it is. `build_export` is a pure function with no database access, and a test records the SQL of an export request and
asserts no findings, evidence, risk or coverage table is read. Changing live rows afterwards does not change the export.

**The paper is a rendering of the same body.** `GET .../report.pdf` returns the stored report as a PDF, built by
`modules/reviews/report_pdf.py` from the body and nothing else: no finding, coverage or project row is read, so the paper
cannot disagree with the JSON export of the same scan. The layout is plain (A4, a title block on the first page and a
running header of project, scan and page number after it, page numbers in the footer, a findings table and one block per
finding) and no section is invented: a part of the body with nothing in it is left out.

**The paper is short on purpose.** The PDF carries the title block, one summary line, the verdict counts, the findings and
their detail, the limitations and one closing line saying per-check detail lives in the app. It does not carry the
coverage table, the snapshot digest, the artifact version, the code index, the model, the manifest or the report schema:
the app is the reference for those, and a two-page record that claimed to print coverage in full would be claiming
something it cannot carry. The JSON export still holds every one of them, and the same body produces both, so nothing is
lost, only left where a reader can page through it. Exclusions stay on the paper as one line, printed only when the run
had any, because a reader must know the review did not cover everything. A body from before `report-2` is rendered as it
is: the guarantee that every check which did not run has its reason in the limitations only holds from `report-2`, and the
renderer refuses a `report-2` body that breaks it rather than print a count with no reason anywhere.

**A scan with no findings still reads as a finished report.** The verdict says `No findings in 12 checks.`, the executed
count read from the body's own coverage, because a clean report is the one most likely to be forwarded and "no findings"
alone cannot tell twelve checks that passed from nothing having run at all. The count is the body's: a body that carries
no executed count gets the plain line rather than a number the renderer worked out for itself. The Findings and Finding
detail sections are absent, because both are built from findings, and the limitations and the closing line still print.
A partial run with no findings leads with `Incomplete:` instead, so the one line a reader skims never reads clean when
checks never ran.

**The paper prints the code a finding was made on.** A `report-3` finding that carries a block prints it at the end of its
detail: a lead line naming the file and the range the block shows and ending with the block's verification in words
(`digest-verified against the scan`), then the stored lines in Courier, one per line of the page, each with its number in
the file in the gutter and a mark on the lines the finding is about, and a line saying how many lines were masked when
any were. The digest is not printed again under the block, because the Evidence line above it already carries it, and the
findings that got no block are counted in one limitation rather than noted under each one. A finding with no block prints
no code section at all. A block whose `verification` is not `digest_verified` is not printed: it was dropped at publish,
so there is nothing on the page to mark, and the page's words for a block are a claim the body has to support. The block
is drawn as one element and moves to the next page whole, because a lead line on one page and the code it names on the
next is worse than a gap. Courier's advance is 0.6 em, so a block and the prose around it do not share a wrap limit and a
wrapped code line continues under the code rather than under the gutter. The 20,000-character budget is the report's and
is spent at publish, worst finding first; the renderer prints what the body carries and never re-allocates it.

The limitations are printed verbatim. The ones that name a check from that run come first, numbered 1, 2, 3 in the
order the section prints them; the standing policy ones follow under a small heading and carry no number, because the
same sentences appear on every report and nobody cites them. The numbers belong to the section, not to the stored list:
numbering by position in the body made a report whose only run limitation was the fourth sentence open the section with
`4.`, a number with no 1, 2 or 3 above it for a reader to resolve. No limitation is reworded, and the order of the
body's list is the order the section prints.

**Names are recorded at scan time, not looked up.** `report-2` adds `project` (`id`, `name`), `asset` (`id`, `identifier`)
and, on each finding, `weakness_name`, all written in the publish transaction from the rows as they stood then. A report is
a record: a project renamed next month must not change what last month's report says it was, and a weakness name changed in
the registry must not rewrite an old finding. A body written before this change carries none of them, and the renderer
prints the identifier it has and says the name was not recorded at scan time. It never falls back to a lookup, which would
put today's database on a page that is supposed to be a record of its own scan.

**Integrity is checked, not assumed.** Report and export recompute the sha256 of the stored body and compare it with
`projection_digest`. On a mismatch they answer a safe 500 `report_integrity`, write a `report.integrity` audit entry (separate
transaction) and serve nothing. They never fall back to recomputing.

**Stable 409 codes.** `report_not_ready` while `queued` or `running`; `no_report` for a finished scan with no stored report
(failed, cancelled).

## Also fixed
`compute_coverage` produced the state `not_executed`, which the `coverage_records` check constraint does not allow, so the
insert would have failed the whole run the first time an eligible file was not read. It now produces `skipped`.

## Consequences
- The export shape changed from `tracex-export-1` (flat `findings`, `coverage`) to `tracex-export-2` (wrapper with the report),
  and then to `tracex-export-3` when the body gained the recorded names and the PDF route was added. Nothing outside the
  repository consumed it.
- Reports published before the names were recorded keep `schema_version` `report-1` and no name fields; they render on paper
  with their identifiers and the line that says the name was not recorded. Nothing is backfilled.
- Runs published before this change hold a `report-0` body (schema_version 0). They still serve through report and export if
  their digest matches; they have no coverage records or evidence entries.
- Not done: a purge or project delete cancels the run in SQL but does not touch its stage rows. The project is already
  inaccessible, so it is only visible to the purge job.

## Amendment 2026-12-08: the export document is `tracex-export-4`

ADR-044 changes what the export returns, so the `tracex-export-3` shape above is the history of this decision, not the
current contract. `report` is the stored body with the code blocks it cannot prove removed (a block whose file no longer
hashes to the recorded digest, or whose masking predates whole-file masking), and the document carries two digests:
`report_digest`, the stored row's, and `report_projection_digest`, the served body's. They are equal unless a block was
withheld. The report route, the JSON export and the PDF serve the same projection, so the property this ADR was written
for still holds: a report and its export cannot disagree.

## Amendment 2026-12-21: the export document is `tracex-export-5`

The stored report body gained the two sections E1.4 asks for (`declared` and `observed`), and `EXPORT_FORMAT` moved to
`tracex-export-5` with it. The number changes when what it wraps changes, which is what the 2026-12-08 amendment to this
record established; nothing about the wrapper itself changed, and both digests are still named.
