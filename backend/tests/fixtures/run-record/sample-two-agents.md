# Run record: two agents on one review (synthetic sample)

> **Synthetic sample: format only, not evidence of a live run.** This record was produced offline from synthetic inputs to exercise the format and the reader. Nothing ran against a provider, no connection was used, and no credential exists for it. A record that claims otherwise is wrong even if every field below is filled in.

- Record version: run-record-1
- Kind: synthetic
- Run: 00000000-0000-4000-8000-00000000e22a
- Status: completed
- Commit: bd2ffc3b7ae70fcbe5e34b79f810d833fa73e582 (Merge #396 into main)
- Connection: synthetic (no connection was used)
- Model: synthetic / synthetic/scripted-model / 2 call(s)
- Fixture: backend/tests/fixtures/run-record/synthetic-tree (sha256 427273c449d48127030fff933253beceb8c4e3ac9f3547a233aca70f326d7ea2)
- Cost: 0 USD (0 charged tokens)
- Agents: AGT-002 executed, AGT-003 executed
- Claims: none

## What this record is

One run of the two specialists the pipeline plans on the same review, recorded so that the connection, the model, the cost, the fixture and the commit can be read together. `scripts/run_record.py check` parses these fields and compares them with the JSON document beside this page; a page and a document that disagree fail that check by field name.

This page is a synthetic sample. It exercises the format and the reader offline, from inputs that never left the machine. It is not evidence that a live run happened and it must not be cited as one.

## What this record does not say

- It says nothing about a provider or a model that is not named above.
- It says nothing about a run that failed, was retried, or stopped early: those are separate runs with separate records.
- It carries no key, no token and no connection secret. The connection is named, never described.
