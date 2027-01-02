# Retention prose that outlived the table it named (13 December 2026)

<!-- docs-paths: historical -->

This was a section of the gap ledger, moved out of it on 2 January 2027 and unchanged, so that
[docs/gaps.md](../../gaps.md) carries only what is open. Its paths, counts and dates are as they were when it was
written.

`security_events` was partitioned by month in migration 0023 and dropped in `0035_drop_unused_tables.py`. The code
followed: `maintenance.PARTITIONED` holds `audit_events` alone, so the pass creates and drops partitions for the one
table that is still there. The prose did not follow, and it is the part a reader trusts when they check what retention
covers:

- `configs/limits.json`'s `_unenforced` note said the maintenance pass drops the month partitions of `audit_events` and
  `security_events`. It names `audit_events` only now.
- Two docstrings in `backend/src/tracex/modules/maintenance/service.py` (`ensure_partitions`, `expire_audit_events`)
  described the same two tables. They name the one table and say when the other went.

What is deliberately left: `docs/adr/016-numeric-limits.md` still describes both tables in its decision text. An ADR's
decision is history and is corrected by a later decision, not by editing it, and the same holds for the dated live-run
record under `docs/records/`. `0035_drop_unused_tables.py` and its tests are the record of the deletion and stay as
they are. The name `expire_audit_events` also stays, because the retention value, the maintenance pass and the runbook
all call it that.
