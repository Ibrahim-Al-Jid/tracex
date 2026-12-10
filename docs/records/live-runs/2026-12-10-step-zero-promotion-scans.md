# Step zero promotion scans, 10 December 2026

The five capabilities marked `supported` were re-run against their four fixture kinds with the pinned engines, so the
state each one carries rests on a scan rather than on the two fixtures that were there before. This is the record the
promotion check reads: a capability above `implemented` names this file, and the file names the capability.

Each fixture tree was scanned with the tool arguments from its own tool definition. A check that reports on `positive`
and stays quiet on `clean`, `fixed` and `near_miss` is doing the one thing the state claims.

| Capability | Tool | positive | clean | fixed | near_miss |
|---|---|---|---|---|---|
| `CAP-WK-001-express-session` | semgrep 1.187.0 | 2 results | 0 | 0 | 0 |
| `CAP-WK-016-cors-any-origin-credentials` | semgrep 1.187.0 | 3 results | 0 | 0 | 0 |
| `CAP-WK-017-npm-non-registry-dependency` | internal-checks 3 | 2 results | 0 | 0 | 0 |
| `CAP-WK-025-aws-access-token` | gitleaks 8.30.1 | 1 result | 0 | 0 | 0 |
| `CAP-WK-002-pypi-lockfile` | osv-scanner 2.7.1, offline | 48 advisories | 0 | 0 | 0 |

## How each one was run

Semgrep, with the check's own rule folder:

    semgrep scan --config catalog/checks/<check>/rules --json --metrics=off --disable-version-check \
        --no-git-ignore --disable-nosem --timeout 20 --jobs 1 catalog/checks/<check>/fixtures/<kind>

Gitleaks, with the check's config:

    gitleaks detect --source catalog/checks/CAP-WK-025-aws-access-token/fixtures/<kind> \
        --config catalog/checks/CAP-WK-025-aws-access-token/rules/gitleaks.toml --no-git --redact \
        --report-format json --report-path /tmp/out/gl.json --exit-code 0 --log-level error

Internal checks, the runner's own script:

    python3 sandbox/checks/internal_checks.py \
        catalog/checks/CAP-WK-017-npm-non-registry-dependency/fixtures/<kind> /tmp/out/ic.json

OSV-Scanner, offline, against the snapshot in the repository:

    OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY=$PWD/catalog/advisories/osv-snapshot osv-scanner scan source --offline \
        --config /dev/null --format json --all-packages --no-resolve --output-file /tmp/out/osv.json \
        catalog/checks/CAP-WK-002-pypi-lockfile/fixtures/<kind>/requirements.txt

## What the two new kinds are

`fixed` is the positive tree with the problem corrected, and `near_miss` is a tree that looks like the problem and is
not. Both must come back empty: a check that fires on the fix reports the repair as the defect, and a check that fires
on the near miss reports a defect nobody has. The near misses are the ones a reviewer will want to look at:

- `CAP-WK-001-express-session`: the cookie's `secure` value is decided at run time instead of being the literal `false`.
- `CAP-WK-016-cors-any-origin-credentials`: `origin: true` without `credentials: true`, so the pair the check reports is
  not there.
- `CAP-WK-017-npm-non-registry-dependency`: dependencies whose names look like git and file specs (`git-url-parse`,
  `file-type`) and are ordinary registry versions.
- `CAP-WK-025-aws-access-token`: the key prefix on its own, and a string too short to be a key.
- `CAP-WK-002-pypi-lockfile`: a package from the same family (`django-filter`) with no advisory in the snapshot.

## The one thing this pass could not show, and why

The pinned OSV snapshot cannot tell a fixed Django from a vulnerable one: every Django version it carries reports
advisories, current releases included. Measured on 10 December 2026 against the snapshot in the repository: 5.2 reports
70, 5.1.10 reports 24, 4.2.20 reports 54, 5.1.4 reports 34, and 1.11.0, which the positive fixture pins, reports 48. A
version bump therefore cannot be the fixed fixture for that capability, and the fixture proves the removal of the
dependency instead of its upgrade. That is a real fix, and the fixture says so in its own comment. The snapshot's Django
entries being that coarse is a defect of the snapshot rather than of the check; it is recorded here rather than smoothed
over, and the capability's limitation is where a reader meets it.
