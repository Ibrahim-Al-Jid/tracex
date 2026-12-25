# Dependency scan and second tool (R1 phase 1.2, tasks C4 and C3)

## Current scanner behavior

OSV-Scanner receives one explicit target per supported input. The sandbox sees only these inputs and the pinned
advisory database. Dependency resolution and uploaded scanner configuration are disabled. The npm files are
`package-lock.json`, `npm-shrinkwrap.json`, `yarn.lock` and `pnpm-lock.yaml`. The PyPI inputs are
`requirements.txt` with exact pins, `poetry.lock` and `Pipfile.lock`. Version ranges, environment-specific
resolution and installed dependencies are outside this check. The Python inventory does not follow includes.

The report records which ecosystem ran and its snapshot version, date and digest. npm uses reviewed GHSA records,
PyPI uses reviewed GHSA and PYSEC records, Go adds the Go vulnerability database's `GO-` records, crates.io adds
RustSec's `RUSTSEC-` records, and Maven uses reviewed GHSA records. Go, crates.io and Maven joined in the detection catalogue work,
step 2.3; a scan that touches one of them names that ecosystem's snapshot in its notes. KEV and EPSS enrichment is pinned to the npm dataset. A tool error
appears as failed coverage for the applicable checks, and the report still includes results from tools that finished.

The [refresh workflow](../../.github/workflows/advisory-refresh.yml) checks both sources weekly and opens a pull
request for changed snapshots. The repository must allow GitHub Actions to create pull requests. Merge the refresh
and rebuild the worker to use it in new reviews. Existing reports retain their original evidence. Run
`python scripts/advisory_snapshot.py verify` and `python scripts/exploit_signals.py verify` to check the pins offline.
The rows below describe the original npm integration.

## What exists

| Part | Where | State |
|---|---|---|
| OSV-Scanner tool definition (offline, v2.7.1, Apache-2.0) | `catalog/tools/osv-scanner.json` | written and tested with the real binary in the sandbox |
| Pinned advisory snapshot | `catalog/advisories/osv-snapshot/` | every reviewed npm advisory in the OSV export: 7,844 GHSA records covering 3,778 packages (built 2026-12-04), SHA-256 pinned, verified in CI |
| Snapshot build and verify | `scripts/advisory_snapshot.py` | `build` needs network and is run by a person; `verify` is offline |
| Lockfile inventory: package-lock v1-v3, yarn.lock classic and Berry, pnpm-lock v5-v9, the Python lockfiles, go.sum, Cargo.lock and pom.xml | `backend/src/tracex/modules/dependencies/lockfiles.py`, with the file names, the format each is parsed as and the directories to skip read from `catalog/ecosystems.json` | written and unit-tested |
| Lockfile matching of yarn.lock and pnpm-lock.yaml | done by OSV-Scanner itself | tested with the real binary: yarn classic, yarn Berry and pnpm v9 vulnerable cases, and a patched yarn clean case |
| Per-tool normalizer map | `NORMALIZERS` in `backend/src/tracex/deterministic/dispatch/normalizers/__init__.py` | tested; a registered tool without one fails with `no_normalizer` |
| Second deterministic tool (TOOL-003 internal checks) | `catalog/tools/internal-checks.json`, `sandbox/checks/internal_checks.py` | ten checks, five on npm packaging and five on PyPI packaging, each with positive and clean fixtures, tested through the sandbox |
| Weaknesses and capabilities | WK-002 for advisories, and the packaging weaknesses WK-003 and WK-017 to WK-023; every check's record is in its own folder under `catalog/checks/` | the PyPI lockfile check is promoted to supported, the npm one and the packaging checks are implemented |

## Offline support check (Blueprint 04: "verify the chosen scanner version supports that mode or block the integration")

Verified on 2 Dec 2026, not assumed. osv-scanner 2.7.1 supports `--offline` with a local database laid out as
`<dir>/osv-scalibr/<ecosystem>/all.zip` and `OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY`
(https://github.com/google/osv-scanner/blob/main/docs/offline-mode.md). It matched a lockfile to the snapshot inside a
network-less namespace and inside the analysis sandbox. The integration is not blocked.

## How a run uses it

1. The pipeline lists the capabilities whose files are present. A tool runs only when one of its capabilities has
   something to check.
2. No supported lockfile: the dependency capability gets coverage state `skipped` with the reason "no supported
   lockfile found, so the dependency task was skipped". The tool never runs, the report limitations repeat the reason,
   and the run is not marked partial (the skip is declared, not a failure).
3. With a lockfile, osv-scanner runs in the `static-offline` profile. The snapshot is bound read-only at `/work/db`;
   the database location comes from the tool definition (`fixed_env`), never from a request.
4. The normalizer turns the raw JSON into observations: one per (lockfile, package version, advisory group); aliases
   are folded into one group. Locators hold path, package, version and advisory id. No snippets.
5. Finding identity for a dependency is `ecosystem:name@version|advisory-id` plus the lockfile path. It does not
   depend on line numbers or file order, so it is stable across runs (tested). Rule matches keep the old identity.

## Limits, stated plainly

- The snapshot holds every GitHub-reviewed advisory (ids starting GHSA-) in the OSV npm export that is not withdrawn and affects at least one npm package: 7,844 records covering 3,778 packages as of 2026-12-04 (before this change it was a curated 531 records for 80 packages around Express). Malware reports (MAL-) and advisories GitHub has not reviewed are left out, and a withdrawn advisory is dropped, so none of those are matched. It is the export of one moment: an advisory published after `export_last_modified` in `SNAPSHOT.json` is not in it. A clean result means "no match in this snapshot", not "no known advisory".
- `verify` recomputes the record list and the package list from the committed zip and compares both with `SNAPSHOT.json`, so a record silently disappearing or being added fails CI. `build` needs network and is run by a person; the bytes are reproducible (sorted records, fixed timestamps, canonical JSON), and rebuilding later gives a different digest because the export moves on.
- A match is not exploitability. Reachability is not analysed. Findings are `needs_review` while the capability is
  implemented.
- TraceX inventories npm, yarn and pnpm lockfiles itself for the report count. pnpm v5 to v9 key forms are covered by unit tests; only v9 is run through OSV-Scanner. Yarn plug-and-play, `resolutions` overrides and workspace protocol packages are not interpreted.
- The internal checks read package.json only: install-time lifecycle scripts, and dependency ranges `*`, `latest`,
  `x` or empty.
- CI downloads the osv-scanner binary and checks its SHA-256. Local tests that need it skip when it is absent
  (`/tmp/sg/bin/osv-scanner`).

## Exploit signals (ADR-030)

Each dependency finding can carry a CISA KEV flag and a FIRST EPSS score, taken from the pinned file
`catalog/advisories/exploit-signals/SIGNALS.json`. The file is keyed by CVE. `python scripts/exploit_signals.py verify` runs offline and fails when the file no longer
covers exactly the CVEs of the committed advisory snapshot or its own digest line does not match. Nothing is
fetched at scan time. Under `risk-policy-3` a signal only raises the risk of a finding that already matched an advisory.
It never creates one.

The build reads the CISA KEV catalog and FIRST's daily EPSS bulk file
(`https://epss.empiricalsecurity.com/epss_scores-current.csv.gz`, linked from `first.org/epss/data_stats`), one download
of about 300,000 scores reduced to the CVEs in the snapshot. `SIGNALS.json` records the KEV catalog version, the EPSS
score date and the EPSS model version, so a stale score set is visible rather than assumed current. KEV is CC0. The
EPSS terms are not stated as a licence, so the report limitations carry the attribution FIRST asks for, the decision is
recorded in `configs/licence-policy.json` and `licence-decisions.md`, and the gap is listed in `docs/gaps.md`.

## Refreshing the snapshot

The data is rebuilt by the refresh workflow, never by the worker or by CI: `.github/workflows/advisory-refresh.yml` runs
weekly (Mondays 03:35 UTC) and on a manual dispatch, rebuilds both snapshots from the OSV export, verifies them against
their manifests, and puts the changed data on the `advisory-refresh/pending` branch. It opens the pull request for that
branch when the repository allows the workflow token to open one; when it does not, the branch is still pushed and the
run opens an issue naming it, so the refresh is one click away rather than waiting in a green run nobody reads.

A maintainer runs the manual dispatch and merges that pull request. The dated record of what a refresh changed is
written by hand under `docs/records/live-runs/`, because the workflow can verify the archive against its manifest but
cannot say what the refresh changed.

The pin records its own date: every `catalog/advisories/osv-snapshot/SNAPSHOT*.json` carries `export_last_modified`, the
`Last-Modified` of the OSV export it was built from, and [tree-facts](../tree-facts.md) prints it for each export. The
refresh workflow itself also prints the age of each export into its run summary, in a step that runs before the rebuild
so it measures the data the checkout carries. It compares the ages with a 30-day figure written in
`scripts/advisory_age.py` as a proposal for review and not as policy: it reads and prints, it fails nothing, and it
changes nothing. Nothing about the age is gated - no required check reports it. At the pin this page was written on, the five exports are 15 to 18 days old against a weekly cadence, so no
refresh is outstanding by that proposal; the data itself has not been refreshed since those dates.

## Found while doing this

The coverage code wrote the state `not_executed`, which the database CHECK does not allow. It now writes `skipped`.
