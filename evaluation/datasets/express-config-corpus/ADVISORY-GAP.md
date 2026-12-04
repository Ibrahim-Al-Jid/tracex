# What the advisory snapshot leaves out

Measures the exclusions of `knowledge/advisories/osv-snapshot/` against the whole OSV npm export
(`https://osv-vulnerabilities.storage.googleapis.com/npm/all.zip`, downloaded 2026-12-04, last modified 12:34 GMT; the snapshot was
built from the 08:33 GMT export). Harness: `evaluation/tracex_eval/advisory_gap.py`; report:
`evaluation/reports/advisory-gap-express-corpus.json`. Re-run: `python -m tracex_eval.advisory_gap run <export all.zip> <osv-scanner>
<report.json> <sources-dir>` from `evaluation/`; the export download is the only network step and is done by a person.

## What the export holds

| Records | Count |
|---|---|
| In the export | 233,654 |
| `GHSA-` (GitHub reviewed) | 8,262, of which 418 are withdrawn |
| `MAL-` (malware reports) | 225,390, of which 337 are withdrawn |
| Other (`EEF-`, `GSD-`) | 1 each |
| In the snapshot | 7,844 |

- The snapshot is every live `GHSA-` record of the export: 8,262 less 418 withdrawn is 7,844, and all 7,844 are found in the export.
- The exclusion "advisories GitHub has not reviewed" removes nothing today: the npm export holds no unreviewed `GHSA-` record. The
  gap is not in reviewed advisories.
- What is left out is malware: 225,053 live `MAL-` records, plus the two other records. A reader of "7,844 of what" should read it as
  "every live reviewed advisory", not "a fraction of the database".
- Freshness: the export moved 4 hours after the snapshot. 30 live `MAL-` records were modified after the snapshot's newest record,
  and no `GHSA-` record.

## Effect on real lockfiles

The Express corpus (62 lockfile repositories, 5,813 distinct npm package names) was scanned with a database that adds every live
record of the export naming those packages (scanned with `--no-ignore`, so the lockfiles a `.gitignore` hides are included).

- 9,831 matches with the full database; 11 of them, 0.11 percent, are made only by it. All 11 are `MAL-` matches, 6 distinct
  (package, version, advisory) triples, in 9 repositories.
- 9 matches are `fsevents` 1.1.2 to 1.2.9 (MAL-2023-462, 4 distinct versions), pinned in lockfiles of older projects. The other 2 are
  `fs` and `http` at `0.0.1-security`, the placeholders npm publishes after taking a malicious package down. A lockfile pinning one means
  the project once resolved a package that was removed for malware.
- No `GHSA-` match differs, because the snapshot already holds them all.

## What it means

- A clean dependency result still means "no match in this snapshot". Measured here it misses malware on 9 of 62 lockfile
  repositories, and nothing else the export knows.
- Adding the malware records would not be a small change. They are 225,000 records, 28 times the snapshot, and the 5,813 corpus
  packages touch 42 of them; a scan that carried them all would load a database of about 220 MB.
  Reports of malware should in any case be labelled apart from vulnerabilities, because the action is different.
- Not measured: advisories newer than any export, advisories OSV does not carry, and non-npm ecosystems (pip, Maven and the rest are
  not scanned at all).
