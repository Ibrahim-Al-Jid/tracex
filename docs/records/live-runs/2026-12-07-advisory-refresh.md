<!-- docs-paths: historical — a dated record of what happened; the paths it names are the ones that existed when it was written. -->
# Advisory snapshot refresh, 7 December 2026

- Date: 2026-12-07T02:17:00Z
- Branch: `feat/tracex-coverage-and-records`
- Commit: `96b5d65` (the refreshed snapshots), `af88084` (the exploit signals rebuilt), `b2d6fc1` (`verify` prints its counts)
- Command: `python scripts/advisory_snapshot.py build`, then `python scripts/advisory_snapshot.py verify`, then `python scripts/exploit_signals.py verify`
- Exit code: 0, 0, 1 before the signals were rebuilt and 0 after
- Result: npm 7,855 records / 3,779 packages / export 7 December 2026 01:33:44 GMT; PyPI 14,419 records / 1,727 packages / export 7 December 2026 00:18:23 GMT

## What the refresh changed

| | npm, before | npm, after | PyPI, before | PyPI, after |
|---|---|---|---|---|
| records | 7,844 | 7,855 | 14,419 | 14,419 |
| packages | 3,778 | 3,779 | 1,727 | 1,727 |
| export last modified | 4 Dec 2026 08:33:36 GMT | 7 Dec 2026 01:33:44 GMT | 6 Dec 2026 16:48:30 GMT | 7 Dec 2026 00:18:23 GMT |
| newest record modified | 2026-12-04T00:30:03Z | 2026-12-05T18:48:25Z | 2026-12-06T02:11:21Z | 2026-12-07T00:15:02Z |
| archive sha256 | `6ef69ba7...` | `144c6736...` | `fb4bf2da...` | `10f95ac8...` |

npm gained 11 records and lost none:

`GHSA-3924-r96c-gp9w`, `GHSA-7356-3q55-jvxm`, `GHSA-786j-gfwp-vhm5`, `GHSA-9239-v992-p74f`, `GHSA-9qc3-h48f-7h96`,
`GHSA-c6wh-w8c3-cv3g`, `GHSA-c8pq-854x-25q2`, `GHSA-mp7h-j8pr-w35w`, `GHSA-mxfr-rg9v-vp3c`, `GHSA-pgmr-8h6h-x8vv`,
`GHSA-w3gc-668g-rf8f`.

PyPI gained and lost no record id, but the export is newer and one record was modified in place: the archive digest
changed and the newest `modified` moved from 6 December 02:11 to 7 December 00:15. A refresh that changes the digest
without changing the id set is still a change to the data.

The exploit signals are built from the snapshot and pin its digest, so the refresh invalidated them: `exploit_signals.py
verify` failed with "exploit signals were built from a different advisory snapshot" until they were rebuilt. They now
carry the new digest, EPSS 2026-12-06 (was 2026-12-03, model `v2026.06.15` unchanged) and KEV catalog 2026.12.04 released
2026-12-04 (was 2026.12.03). This is the order the refresh workflow uses: snapshot, then signals if their verify fails,
then verify both.

## What the refresh does to the two fixtures that exercise WK-002

Measured, not assumed: OSV-Scanner 2.7.1, the binary and checksum CI pins
(`fb7dab19a8bd9bbe5c3189f09d4b7ee1820c9553a23bac202648a56efd2f6ee8`), run offline against the old snapshot and then the
new one, with the tool's own arguments from `tool-definitions/osv-scanner.json` (`scan source --offline --no-resolve
--all-packages`).

| Fixture | Advisories, old snapshot | Advisories, new snapshot | Added | Removed |
|---|---|---|---|---|
| `rules/dependency/fixtures/positive/package-lock.json` | 4 | 4 | none | none |
| `rules/dependency/fixtures/pypi/positive/requirements.txt` | 48 | 48 | none | none |

The npm fixture finds `GHSA-29mw-wpgm-hmr9`, `GHSA-35jh-r3h4-6jhm`, `GHSA-r5fr-rjxr-66jc` and `GHSA-xxjr-mmjv-4gpg` on
both snapshots. So the coverage delta of this refresh on the fixtures is zero, and a reader does not have to take that on
trust.

## What the snapshot still does not match

Advisories published after the export, malware reports (`MAL-`), advisories GitHub has not reviewed, and withdrawn
advisories. A clean result means no match in this snapshot, not that the dependency is safe. The ledger entry in
`docs/foundation/known-gaps.md` carries the same statement with these counts.

## Cadence

Weekly, Mondays 03:35 UTC, plus a manual run (`.github/workflows/advisory-refresh.yml`). Each run rebuilds both
snapshots, verifies them and opens one pull request; the dated record of what a refresh changed is written by hand here,
because the workflow can verify an archive against its manifest but cannot say what the refresh added or removed.

## What did not run

- A review against the refreshed snapshot: no model-provider key exists here, and a review needs PostgreSQL and the
  sandbox. The fixture scans above are the dependency check's own tool invocation, not a review.
- The `docker` and `web-e2e-real` CI jobs, which would exercise the worker image that copies the snapshot. This refresh
  has not been through CI when this record was written.
