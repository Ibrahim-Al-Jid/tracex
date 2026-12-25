# 056 An imported observation is its own table, `imported_observations`

**Status:** accepted, 21 December 2026. Adds the table the phase 3 intake items write (E1.3), and the name the rest of
the design refers to.

## Context

Two different records are both called "an observation" in this project, and only one of them exists today.

- `observations` is what a run found. It is written by the pipeline, it belongs to a run and a scope, it points at a tool
  run and a rule, and it is evidence for a finding. It is append-only, run-scoped, and it is deleted with the project.
- An imported observation is what the owner says about their environment: a sanitized export from a cloud account, a
  dependency inventory, a list of deployed services, with the source it came from, the time it was captured and the
  environment it describes. Nothing ran to produce it. It is a declaration, and the report separates it from what the
  review observed in the source tree.

They agree on one word and on nothing else. The first is evidence with a locator that resolves in a snapshot; the second
is a claim about a system the review never touches, with a capture time that decides whether it is stale. A finding is
never built from an imported observation, and an imported observation is never a coverage record.

The tempting shortcut is one table with a flag: `observations.origin` = `run` or `imported`, null columns on both sides
of the divide. It fails on the constraints. `observations` is run-scoped through composite keys
(`(project_id, run_id, id)` and `(project_id, run_id, scope_id)`), so an imported row would carry a null `run_id` and a
null `scope_id` and drop out of every key that makes the run-scoped reads safe; the unique keys, the foreign keys and the
purge all key off the run. A flag also makes every reader responsible for remembering to filter, and the one that forgets
puts an imported claim in the evidence list of a finding. The design already names the split as its own item (the naming
split in `docs/blueprint/07-delivery.md`), which is this decision written down before the table existed.

## Decision

The table is `imported_observations`, project-scoped, one row per imported record, and it is not a variant of
`observations`:

- `project_id` and `asset_id`: which project and which declared asset it describes.
- `artifact_version_id`: the stored sanitized bytes, when the import kept them.
- `source`: where it came from, in the owner's words or the exporting system's name.
- `captured_at`: when the exporting system captured it. Not nullable, and never defaulted to now: an imported observation
  with no capture time is rejected rather than stamped with the time of the upload.
- `environment`: the environment it describes (`production`, `staging`, an account name), because the same inventory from
  two environments is two observations.
- `content`: the sanitized content, and `content_digest` and `content_bytes` beside it, so the bytes are pinned the way
  every other artifact in this project is pinned. The digest is taken over the JCS (RFC 8785) serialisation of that JSON,
  and the row says so in `content_digest_serialization` (`jcs-rfc8785-v1`, not nullable and not defaulted): a digest of a
  JSON document depends on how it was serialised, so a row that does not name the form cannot be re-checked when the rule
  changes. This is also why the digest does not depend on `JSONB` key order.
- The ceilings are the endpoint's, decided on 21 December 2026: 10 MiB and 10000 records for an imported observation, and
  5 MiB for an OpenAPI contract or a policy, measured on the encoded bytes that are stored - the same bytes the digest
  covers. An OpenAPI document and a policy are stored and returned byte for byte as they were accepted, with no
  re-encoding, and the digest and the 5 MiB are over exactly those bytes. All three arrive over a streamed upload path,
  not an inline body: the 1 MiB guard that already exists for inline requests stays as it is and is not the ceiling these
  limits are measured against. The database's 16 MiB and 10000 are backstops
  on `content_bytes`, not a limit anybody asked for.
- `record_count`: 1 on every row, because a row is one record. It was written as the number of records a row's content held, when a row held a whole record set; see the note at the end.

The name is the same in the ADR, in `schema.py`, in the migration and in the service that writes it. A rename is a new
decision, not an edit.

## Consequences

- The report can say "declared" and mean a table, and "observed" and mean the findings, without a flag deciding which.
- `observations` keeps its meaning and its keys. Nothing about a run's evidence changes, and no column of it is touched.
- Two tables with one word in their name is a reader's cost, and it is paid once in each of them: the docstring of the
  schema entry and this ADR say which is which.
- The project purge removes imported observations with the project, like every other project-scoped row. They are not
  audit records.
- A future "observation" that is neither a run's evidence nor an owner's declaration needs its own name and its own
  decision. This one does not stretch.

## Superseded, in part

This decision was written when a stored observation was one row holding a whole record set. The decisions of 23 and 24
December 2026 replaced that model: one row per record, each carrying its own source, capture instant and content digest,
all the rows of one import written in one transaction. The two sentences above that described the older model have been
corrected in place and `record_count` now says what is true of a row. The reasoning that follows is kept as written,
because it is why the table is its own rather than a column of something else; only the row granularity changed.
