# Run records: one page, one document, and a reader that compares them

A run record says what a run did, in a form a reviewer can check. This folder holds them, and
`scripts/run_record.py` writes and reads them.

**A record produced on this machine from synthetic inputs is a sample. It verifies the format and it is not evidence
that a live run happened.** The format makes that impossible to miss rather than leaving it to a footnote: a sample
carries `"kind": "synthetic"`, its page opens with a banner saying so, and the reader refuses any record that is
synthetic and carries a claim at the same time. Only a run made by the maintainer's team, on their own connection,
produces a record whose `kind` is `live` and which may name the requirement it is evidence for.

## The format, `run-record-1`

One markdown page, `<name>.md`, and one JSON document beside it, `<name>.json`. The page is for a reader; the document
is what a check compares against. `scripts/run_record.py check <page>` parses the page's fields, compares every one
with the document, and fails by field name when they disagree, when a field is absent from either, or when the record
as a whole breaks a rule below.

Four facts are required, each rejected on its own rather than as part of a bundle:

| Field | What it has to be | Why |
| --- | --- | --- |
| `connection.name` | the connection the run used, by name | a run nobody can name the connection of is not repeatable, and a name is not a secret |
| `model.provider` and `model.models` | the provider and at least one model id | "a model answered" is not a claim anyone can check |
| `fixture.path` and `fixture.sha256` | the tree or file the run scanned, and its digest | the path alone survives an edit; the digest does not |
| `commit.sha` | the full 40-character commit the run was on | a branch or a short sha names a moving target |

Two of the records here predate this format and are kept as they were written: `2026-12-06-live-run-specialist-completed`
has no `agents` list, and `2026-12-06-github-intake-route` carries a text `commit` where the format wants the sha and
its subject. The reader names the field each of them lacks and stops there, instead of failing on the first absent key:
an old record and a broken one therefore read differently, the old one naming a field the format added later. A missing
companion is not a parse failure either: most run records have no JSON document beside them, because the document came
with the format. How many is a count of this folder, and this page does not type it.

The rest of the document:

```json
{
  "record_version": "run-record-1",
  "kind": "live",
  "run": {"id": "<run id>", "status": "completed", "finished_at": "<ISO 8601>"},
  "commit": {"sha": "<40 hex>", "subject": "<the commit's subject>"},
  "connection": {"name": "<connection name>"},
  "model": {"provider": "<provider>", "models": ["<model id>"], "calls": 2},
  "fixture": {"path": "<path>", "sha256": "<64 hex>"},
  "cost": {"currency": "USD", "amount": "0.0000", "charged_tokens": 0},
  "agents": [{"id": "AGT-002", "state": "executed"}, {"id": "AGT-003", "state": "executed"}],
  "claims": []
}
```

Rules the reader enforces, beyond the four facts:

- **Both agents executed.** `AGT-002` and `AGT-003` both have to be present with `state: executed`. A record where
  the reviewer was skipped is a record of a partial pipeline, and it is refused rather than read as a pass.
- **No claim on a partial run.** If `run.status` is `partial`, `claims` has to be empty.
- **No claim on a sample.** If `kind` is `synthetic`, `claims` has to be empty.
- **The page and the document agree**, field by field, in both directions: a field the page drops and a field the page
  adds are both failures.

## Producing a record

The record is derived from the run's own report rather than typed by hand, so the numbers in it are the run's:

```bash
python scripts/run_record.py write \
  --report <the run's report JSON> \
  --connection "<the connection the run used, by name>" \
  --fixture <the tree or file the run scanned> \
  --kind live \
  --cost-amount <what the run cost> --cost-currency USD \
  --claim E2.2 \
  --title "two agents on one review" \
  --out docs/records/live-runs/<date>-e2-2-two-agents.md
```

`write` reads the agents from the report's `coverage.records` (`agent:AGT-002`, `agent:AGT-003`), the provider, the
models and the call count from its `model` block, and the status from `partial`; it reads the commit from the tree
unless `--commit` names one. It validates before it writes and refuses to produce a record that `check` would reject,
so a missing fact fails at the point of writing rather than in review. Nothing in a record is a credential: the
connection is named, never described, and no key or token has a field here.

Then, on any copy of the tree:

```bash
python scripts/run_record.py check docs/records/live-runs/<date>-e2-2-two-agents.md
```

Exit 0 when the record is well formed and the page agrees with its document; 1 with the problems on stderr otherwise.

## The sample in the tree

`backend/tests/fixtures/run-record/sample-two-agents.md` and its `.json` are a synthetic sample, generated from
`backend/tests/fixtures/run-record/synthetic-report.json` and the invented tree in
`backend/tests/fixtures/run-record/synthetic-tree`. They exist so the format has a worked example and so
`backend/tests/test_e2_2_run_record.py` has something to read; every rejection the reader implements has its own case
there. The sample is not a record of anything that happened.

## What a record does not say

A record covers one run. It says nothing about a provider or model it does not name, nothing about a run that failed,
was retried or stopped early, and nothing about a deployment. Records made before this format exist in this folder as
prose pages written by hand, such as `docs/records/live-runs/2026-12-06-live-run-specialist-completed.md`; they are
history and are not rewritten into it.
