# The restore drill: a populated database, dumped and read back (26 December 2026)

This is the run REQ-027 was missing. The backup/restore smoke script had only ever restored the migrated schema of an
empty database, which proves the script and proves nothing about data. This page records a restore of a database with a
finished review in it.

## What ran

```
cd backend
python backend/scripts/restore_drill.py
```

`backend/scripts/restore_drill.py` builds the database with the product's own paths, not with inserts: it migrates a scratch
database, creates an account, a project and an asset through the API, uploads the `positive` fixture archive, runs the
scan to completion through `process_job`, and then hands the database and its object store to
`scripts/backup_restore_smoke.sh`, which dumps it, restores the dump into a second database and compares the row count of
every public table.

The output, verbatim:

```
review: scan 71572e5c-bff3-490d-a92c-0d17808b6aac in project 23f7ecf5-673f-4f68-82e8-90902b95014b finished 'completed'
review: 1 findings in the stored report
before: projects 1, assets 1, artifacts 1, artifact_versions 1, reviews 1, review_runs 1, findings 1, finding_occurrences 1, reports 1, exports 1, tool_runs 2, coverage_records 78
dump postgres
restore into tracex_restore_1798290359_9131
objects: 2 files archived and listed
OK: 53 tables restored with identical row counts (dump 228627 bytes)
restore drill: PASS (12 tables counted, all tables compared by the smoke script)
```

## What the numbers mean

- The review finished `completed`, and its stored report carries **1 finding**, so the tables under comparison are the
  ones a customer would miss rather than empty ones. The drill refuses to continue on a review that finished badly or a
  report with no finding.
- **53 tables** were restored with identical row counts, compared table by table by the smoke script, and the drill
  prints the twelve that hold the review: project, asset, artifact and its version, review, review run, finding, finding
  occurrence, report, export, the two tool runs and the 78 coverage records.
- The object store was archived beside the database (**2 files**: the uploaded archive and the stored report) and the tar
  was listed against the directory.
- The dump is 228,627 bytes.

## Where it ran, and what it therefore does not establish

The database was an embedded PostgreSQL server started by the same package the test suite uses (`pgserver`), deleted
afterwards, and the analyzer binaries were the versions the repository pins (`semgrep` 1.187.0, `osv-scanner` 2.7.1,
`gitleaks` 8.30.1, `trivy` 0.77.0) with the digests `catalog/tools/tool-pins.env` carries.

What that leaves open, and what keeps REQ-027 `partial`:

- **Not the machine that runs the stack.** The product runs as a Docker compose stack on the owner's machine
  (`compose.yaml`), and the restore has not been run there. This drill runs where the drill runs.
- **Row counts are not meaning.** The smoke script says so of itself: it proves the rows came back, not that they mean
  what they meant. The drill adds that a review and its report are among them; it does not read the restored report back
  through the API.
- **Retention is not exercised.** The dump was taken at one moment from one database; no backup older than the 35-day
  `backup_retention_days` window, and no purge, is part of this run.

## Reproducing it

`TRACEX_TEST_DATABASE_URL` wins over the embedded server, so the drill can run against a server that already exists;
`--keep` leaves the scratch directory behind. The smoke script needs `pg_dump`, `pg_restore` and `psql` on `PATH` from
the server's own version.
