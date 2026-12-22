# ADR-050: The report body stays a versioned document, not a contract component, for R1

Status: **deferred** (8 Dec 2026). No code change. `frontend/src/modules/assessments/reports/api.ts`,
`backend/src/tracex/api/routes/scans.py`, `backend/src/tracex/modules/reviews/report.py`.

## Context
`GET /v1/projects/{project_id}/scans/{scan_id}/report` returns the stored report through `JSONResponse` with no response
model, so the OpenAPI document declares an open object and there is nothing generated for the web client to import. The
client therefore hand-writes five shapes in `frontend/src/modules/assessments/reports/api.ts` (`EvidenceEntry`,
`ReportSnippet`, `ReportFinding`, `CoverageRecord`, `TracexReport`), and says at the declaration that they move into the
generated types when a schema exists.

The report is not an undesigned document. `report.py` builds it once in the publish transaction, it carries
`schema_version` and `EXPORT_FORMAT` (`tracex-export-5` since 21 December 2026), the report and export routes verify the stored body and its
digests before serving it, and ADR-044 governs what a served report is: the stored report minus the blocks it cannot
prove. What is missing is a declared type, not a shape.

The same gap was closed for the session in the same week (`SessionOut`, CTR-001) because there the field set was already
specified and nothing had to be decided. The report is the other case: writing the type is the decision.

## Decision
- **For R1 the five shapes stay hand-written**, with the reason recorded where they are declared, and the report contract
  is a scheduled item rather than a gap to close now.
- **The question that comes first is what the report is**: a published document with a version a client may pin to, or an
  internal projection that follows the pipeline. It is answered against the next milestone's report changes, not against
  this one's, because that is when the answer stops moving.
- **No partial component.** Typing the stable fields and leaving the open ones as plain objects would produce a schema
  that has to be broken later, so it is not built.
- **When it is built, the model is the builder's own contract**: `report_body` validates the document it built before
  serving it, and a test over a stored older body proves a report written before the model still validates. A model that
  only describes today's output would reject the reports already in the table.
- **Four maps have to be settled in that decision**: `locator`, `comparison`, `code_index`, and the snippet line objects.
  Three fields stay optional for as long as stored reports predate them: `artifact_version_id`, `snippet`, and
  `snippet_status`.

## Consequences
- R1 keeps a hand-written type that can drift from the served body, and nothing catches the drift at build time: a field
  the report stops carrying is a runtime `undefined` on a screen, not a type error. What limits the damage is that the
  report screens read the fields the report tests already cover.
- The five shapes must not grow new fields by hand without this decision. A field added by hand is a field the contract
  will have to honour, and that is the one way this deferral can cost more than it saves.
- REQ-010 stays `partial` for its guidance field, which is unrelated to this: the report body carries the code blocks, and
  the missing part is the guidance that would sit next to them.
- What would reopen it: the published-document decision itself, a second consumer that needs the shape guaranteed (the
  PDF renderer and the JSON export already read the same stored projection inside the backend), or a report change that
  needs a client-side guarantee rather than a best effort.
- What proves the deferral is honest: `backend/tests/test_report_pdf.py`, `backend/tests/test_snippets.py` and the report
  route's own tests keep the served body covered while no type describes it.

## Later decision (2026-12-13): the body is declared in the contract, and the hand-written type is gone

Status: accepted. Amends the first consequence above, which says R1 keeps a hand-written type that can drift from the
served body. The decision itself stands: the stored body is still the versioned document this ADR describes, the route
still serves the bytes that were stored, and no model validates a report on the way out.

What changed is only the description. `GET /v1/projects/{project_id}/scans/{scan_id}/report` now declares the body as
the `TracexReport` component (`backend/src/tracex/api/schemas/report.py`), generated into the frontend types, and the
frontend no longer keeps a type of its own (TX-029). The drift this ADR accepted is now caught in two places instead of
one: `backend/tests/test_report_contract.py` compares the declared key set with the keys `projection.build_payload`
writes, and the frontend `report-shape.test.ts` compares the type with a body the projection produced. Neither changes
what a report says, and the fields this ADR requires to stay optional (`artifact_version_id`, `snippet`,
`snippet_status`) stay optional in the schema, as do the four it says must be settled before a model can be written
(`project`, `asset`, `manifest`, `fallbacks`, `model`), because a stored report may predate them.

Still open, and unchanged by this: a model that validates a served report against a schema. The schema now exists, so
that is a smaller step than it was, and it is still not taken here.
