# Dependency and licence decisions, in the order they were made

Task A7 asks for dependency and licence decisions to be logged as they happen rather than reconstructed later. This
is that log. Each row names the date, the decision, where the reasoning lives and what would reopen it. It records
decisions; it is not legal advice, and the licence strings come from package metadata (`scripts/version_manifest.py`).

The enforcement is one command, run in CI in the `backend` job: `python scripts/version_manifest.py`. It fails when a
dependency's licence is neither on the allowlist in `configs/licence-policy.json` nor recorded as a reviewed exception,
when a tool or tool definition has no recorded licence, when the advisory snapshot has none, or when the manifest,
the lock files and the CI pins disagree. So a new dependency with an unusual licence stops the build until someone
writes a row here.

## Decisions

| Date | Component | Licence | Decision | Where the reasoning lives | Reopens if |
|---|---|---|---|---|---|
| 2026-12-02 | `psycopg` (Python driver) | LGPL-3.0-only | **Accepted.** Used unmodified as a separate, pinned library; TraceX runs as a service and is not distributed, so the relink and replace obligation is not triggered today. | ADR-012, `configs/licence-policy.json` (`reviewed_exceptions`) | TraceX is distributed to any third party, or `psycopg` is patched or vendored. Then re-review before that happens. |
| 2026-12-02 | `python-dateutil` | Dual: Apache-2.0 for relicensed and newer contributions, BSD-3-Clause for the legacy code | **Accepted.** Both licences are on the allowlist. | `configs/licence-policy.json`; the bundled LICENSE at `python-dateutil` 2.9.0.post0 | The package's reported licence changes. |
| 2026-12-02 | Semgrep Community Edition (engine) | LGPL-2.1 | **Accepted.** Unmodified command-line tool run in the sandbox, installed from PyPI at a pinned version. Only rules written by TraceX in `rules/` are used: rules from the Semgrep Registry or the semgrep-rules repository are under the Semgrep Rules License v1.0, which permits internal business use only and forbids use in a competing product or SaaS offering, so they are neither used nor bundled. | `configs/licence-policy.json` (`tools.semgrep`), https://docs.semgrep.dev/licensing | A rule from the registry is wanted, or TraceX is offered as a competing service using Semgrep's rules. |
| 2026-12-02 | OSV-Scanner | Apache-2.0 | **Accepted.** Unmodified release binary, run offline, pinned in CI with a SHA-256 check. | `configs/licence-policy.json` (`tools.osv-scanner`) | The pin changes to a build from another source. |
| 2026-12-02 | Internal reviewed checks (TOOL-003) | TraceX-authored | **Accepted.** Standard-library Python script in `analyzer-runtime/checks/internal_checks.py`, run in the sandbox. | `configs/licence-policy.json` (`tools.internal-checks`) | It starts embedding third-party code. |
| 2026-12-02 | GitHub Advisory Database records (offline snapshot) | CC-BY-4.0 | **Accepted with attribution.** The report carries the attribution. The snapshot now holds every reviewed npm advisory in the OSV export (7,844 GHSA records covering 3,778 packages on 2026-12-04), not the full export: malware and unreviewed records are excluded. | `knowledge/advisories/osv-snapshot/SNAPSHOT.json` (`licence`), `docs/foundation/dependency-scan.md` | The snapshot is regenerated from another source, or the report stops carrying attribution. |
| 2026-12-02 | CISA KEV catalogue | CC0 1.0 | **Accepted.** No attribution obligation. | ADR-020, `docs/foundation/known-gaps.md` | CISA changes the terms. |
| 2026-12-02 | EPSS scores (FIRST) | No formal licence text as of 2 Dec 2026 | **Accepted on the publisher's stated free-use policy with attribution**, which the report's limitations carry. FIRST publishes EPSS free of charge with no registration and asks for attribution; the FAQ, data pages, API and the `empiricalsec/epss_scores` repository (no LICENSE file) were checked. Re-checked on 4 Dec 2026 when the build moved to FIRST's daily bulk CSV: unchanged. | ADR-020, `docs/foundation/known-gaps.md` | FIRST publishes terms, or changes them. |
| 2026-12-02 | `pgserver` (embedded PostgreSQL, tests only) | Declares no licence in its metadata | **Open.** Test-only, never shipped, so nothing is distributed with it today; the licence has not been verified. | `configs/licence-policy.json` (`reviewed_exceptions.python:pgserver`), `docs/foundation/known-gaps.md` | Any move to ship it, or the licence is identified. Then record the decision here. |
| 2026-12-03 | npm dependencies (278 packages) | Recorded per package | **Accepted by allowlist.** `docs/foundation/version-manifest.json` records each package's version and licence; `configs/licence-policy.json` lists the allowed markers (MIT, BSD, Apache, ISC, PSF, Python-2.0, MPL, 0BSD, Unlicense, CC0, Zlib, BlueOak, Public Domain). | `docs/foundation/version-manifest.json`, `configs/licence-policy.json` | A dependency arrives under a licence outside the list. |

## What this log does not cover

- Container base images (`postgres:16`, the Python and Node images the Dockerfiles build from). Their licences are
  not recorded here; a release that ships images needs them in the manifest (section 3 of
  [`../releases/r1-release-manifest.md`](../releases/r1-release-manifest.md)).
- Transitive licences that package metadata reports wrongly. The check reads metadata, which is a first filter.
- Any obligation that only starts on distribution. TraceX is a service today; the `psycopg` and Semgrep rows say what
  changes if that changes.
