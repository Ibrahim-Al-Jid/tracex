<!-- docs-paths: historical — a dated record of what happened; the paths it names are the ones that existed when it was written. -->
# Advisory snapshot refresh, 9 December 2026

- Date: 2026-12-09T21:53:00Z
- Branch: `phase5/catalogue-to-100`
- Command: `python scripts/advisory_snapshot.py build --ecosystem PyPI`, then `python scripts/advisory_snapshot.py verify --ecosystem PyPI`, then `python scripts/exploit_signals.py verify`
- Exit code: 0, 0, 0
- Result: PyPI 14,438 records / 1,731 packages / export 9 December 2026 21:48:46 GMT; npm untouched at 7,855 records / 3,779 packages

## Why only PyPI was rebuilt

The advisory check's repaired tree needs a Django release the advisory data does not match, and the 7 December export
carried none: every Django release in it matched at least one advisory, so a bumped pin was still a finding and the
repaired tree could never be quiet. The snapshot is this repository's own pinned data, so the fix is to pin it forward to
the current export rather than to substitute a different package. The npm snapshot was not rebuilt and its counts cannot
have moved; a refresh that rebuilt it would be a separate change with its own record.

## What the refresh changed

| | PyPI, before | PyPI, after |
|---|---|---|
| records | 14,419 | 14,438 |
| packages | 1,727 | 1,731 |
| export last modified | 7 Dec 2026 00:18:23 GMT | 9 Dec 2026 21:48:46 GMT |
| newest record modified | 2026-12-07T00:15:02Z | 2026-12-09T20:11:04Z |
| archive sha256 | `10f95ac8...` | `0c38be4e...` |

PyPI gained 19 records and lost none: `GHSA-6h9h-5c4r-fqgf`, `GHSA-6w35-hmhh-pv63`, `GHSA-6x95-wq6m-qwpf`,
`GHSA-79vf-xh44-8cpm`, `GHSA-7fqg-chmv-c89g`, `GHSA-8rrx-5c4m-whxc`, `GHSA-976q-w6ch-6w82`, `GHSA-c57w-9q2x-54pc`,
`GHSA-ccv3-xq4j-5gw7`, `GHSA-cx9c-3cc5-gg94`, `GHSA-f5mx-f697-fcp9`, `GHSA-fpxw-qr53-pxfp`, `GHSA-g52p-phr3-hvx9`,
`GHSA-grm3-hcqf-hm28`, `GHSA-m7hp-ffpv-6jhv`, `GHSA-ppqv-h89f-6q9p`, `GHSA-vwcw-r26r-22cc`, `GHSA-x6qc-fv74-f8r2`,
`GHSA-x88r-fhx7-52h6`.

## What the refresh does to every record that reads it

Two capability records run OSV-Scanner, and both were re-measured with the tool's own arguments from
`catalog/tools/osv-scanner.json` (`scan source --offline --no-resolve --all-packages`), against the old snapshot taken
from the previous commit and the new one, fixture by fixture.

| Record | Fixture | Advisories, old | Advisories, new |
|---|---|---|---|
| `CAP-WK-002-pypi-lockfile` | `positive` (`Django==1.11.0`) | 48 | 48 |
| `CAP-WK-002-pypi-lockfile` | `clean` | 0 | 0 |
| `CAP-WK-002-pypi-lockfile` | `fixed` (`Django==6.1.4`) | n/a, the tree is new | 0 |
| `CAP-WK-002-pypi-lockfile` | `near_miss` | 0 | 0 |
| `CAP-WK-002-npm-lockfile` | `positive` | 4 | 4 |
| `CAP-WK-002-npm-lockfile` | `clean` | 0 | 0 |

No record's finding count moved. The npm record reads the npm snapshot, which this refresh did not touch, so its two
numbers are the 7 December record's numbers and the same scan confirms them.

## The Django ladder the repaired tree rests on

One scan per release against the new snapshot: Django 5.2.0 matches 70 advisories, 6.1.0 still matches 1, and 6.1.3 and
6.1.4 match none. 6.1.4 is the newest release the export carries, so the repaired tree pins 6.1.4. The ladder is in the
fixture's own header as well as here, because the next person to change that pin should not have to rediscover it.

## What the snapshot still does not match

Advisories published after the export, malware reports (`MAL-`), advisories GitHub has not reviewed, and withdrawn
advisories. A clean result means no match in this snapshot, not that the dependency is safe. The ledger entry in
`docs/gaps.md` carries the same statement with these counts.

## What did not run

- A review against the refreshed snapshot: a review needs PostgreSQL and the sandbox, and the fixture scans above are the
  dependency check's own tool invocation, not a review.
- The `docker` and `web-e2e-real` CI jobs for this commit, which would exercise the worker image that copies the snapshot.
  This record was written before the run finished.
