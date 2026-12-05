# What one status poll costs

The status route (`GET /v1/projects/{id}/scans/{scan_id}/status`) is the one endpoint whose load is set by people
rather than by scans: every open client polls it while a scan runs. It answers `coverage` from the same
digest-checked report body that `/report` and `/export` serve, so that it can never show a number no other route
would serve. The cost of that choice had been estimated in [structure.md](structure.md) and never measured.

This note has the measurement. The decision it supports: keep the behaviour, and treat the numbers below as the
crossover to watch, not a reason to change the route today.

## What a poll does

Three reads, in this order (this is the poll as it was measured; the status route has since gained two more, see below):

1. `modules/reviews/stages.py:rows` — the stage rows of the run.
2. `SELECT 1 FROM reports WHERE run_id=… AND project_id=…` — whether a report exists at all (`report_available`).
3. `modules/reviews/report.py:load_report` — the stored body and its digest, then `sha256` over the whole body and
   `json.loads` of it, to read `coverage`.

The third is the one that scales with the report: the body is inline in `reports.payload_ref`, so the poll moves the
whole report out of Postgres and hashes and parses it on every request.

## How it was measured

`backend/tests/test_status_poll_cost.py` builds a completed run with 25, 400 and 1,600 findings, publishes a report
body shaped like the one the pipeline writes, and polls the route twenty times per size. It records the statements the
poll runs (`before_cursor_execute`), the size of every `sha256` input during a poll, and the median wall time of a
poll through the test client. The hash and the parse are also timed on their own, without HTTP, so the two costs can
be told apart. Times are from one development machine and are indicative; the byte counts are exact.

| findings | report body | statements per poll | bytes hashed per poll | poll, median | hash + parse |
| --- | --- | --- | --- | --- | --- |
| 25 | 24 KB | 6 | 24 KB | 3.0 ms | 0.07 ms |
| 400 | 346 KB | 6 | 346 KB | 3.9 ms | 1.02 ms |
| 1,600 | 1.38 MB | 6 | 1.38 MB | 9.3 ms | 4.08 ms |

**Update after the agent and activity reads (Phase 1.4).** The status route now also reads the run's specialist and reviewer
rows (`agents`) and its persisted model-unit activity (`activity`), two more statements, so a poll is 8 statements
where it was 6, and still the same at every report size. The 8 is the count reported when the same test was run on that
change, not a new measurement made for this note; what CI pins is that the count is equal at 25 and 1,600 findings and
within the cap of 10 in `backend/tests/test_status_poll_cost.py`. The two new reads are over small row sets and do not
touch the report body, so the bytes hashed per poll and the millisecond figures in the table above are unchanged in
kind but were measured before them and have not been re-run.

The poll hashes 43 bytes more than the body at every size: the request's own plumbing, not the report. The statement
count does not move with the report; the bytes moved per poll do, linearly.

## What the numbers say

The report work is a few percent of a poll on a small report and the largest single cost on a large one: 2 percent of
the poll at 24 KB, 26 percent at 346 KB, 44 percent at 1.38 MB.

At the load target in [structure.md](structure.md) section 3 (50 status polls per second, one API instance), the same
numbers per second of steady state:

| report body | bytes read from Postgres | CPU spent hashing and parsing |
| --- | --- | --- |
| 24 KB | 1.2 MB/s | 3.6 ms/s (0.4 % of a core) |
| 346 KB | 17 MB/s | 51 ms/s (5 % of a core) |
| 1.38 MB | 69 MB/s | 204 ms/s (20 % of a core) |

So: affordable at the sizes a normal scan produces, and the first thing to break if reports get large, because it
scales with report size times poll rate rather than with anything the system can bound.

## The decision

Keep it as it is. The correctness property (status can never show coverage that `/report` would refuse) is worth 1 ms
on a 346 KB report, and a normal report is well under that. Nothing in the poll's shape needs to change to hit the
section 3 target at those sizes.

If the load test or production shows reports above roughly a megabyte per poll at the target rate, the fix is known
and small: `reports` gains a `coverage` column, written in the same publish transaction that writes the body and its
digest, and the status route reads that column instead of the body. `/report` and `/export` keep verifying the digest,
which is where the check protects a customer. That turns a poll from 1.38 MB and 4.1 ms of hashing into about a
kilobyte and nothing, and it is a change to one write and one read, not to the report contract. It is not built now,
because the measurement does not ask for it.
