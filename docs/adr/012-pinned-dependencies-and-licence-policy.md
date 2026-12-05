# ADR-012: Pinned dependencies and licence policy

Status: accepted (foundation)

## Context
The Blueprint requires exact versions, lockfiles and a licence review before any dependency is relied on.

## Decision
- Python: backend/requirements.lock pins the full resolved closure of backend/pyproject.toml, extras included, and every
  pin carries the sha256 of every file PyPI publishes for that release. Installs use it as a requirements file with
  hash checking on (`pip install --require-hashes -r backend/requirements.lock`), and the project itself goes in
  without dependencies (`pip install --no-deps -e ./backend`), because pip cannot hash-check an editable path.
- Web: apps/web/package-lock.json with exact versions in package.json; CI uses `npm ci`.
- Tools: the Semgrep version is pinned in the CI workflow.
- docs/foundation/version-manifest.json lists every version and licence. `python scripts/version_manifest.py` fails on drift between manifest, lock files and CI pins, and on any licence outside configs/licence-policy.json that has no recorded review.
- Licences come from package metadata. This is a first filter, not legal review.

## Consequences
Two dependencies are recorded as reviewed exceptions in configs/licence-policy.json. psycopg (LGPL-3.0) is **accepted and closed** (decision below). pgserver's metadata declares no licence either, and its licence was identified on 2026-12-05 as Apache-2.0 from the shipped wheel and the repository (test-only, never shipped), so the exception stays for the metadata and the decision is closed.

## psycopg (LGPL-3.0): accepted on 2026-12-02
On 2026-12-02 the product owner said to accept the licence on the engineering lead's recommendation. The recommendation is to accept LGPL-3.0 for psycopg. The reasoning that matters legally:
- **Used unmodified, as a separate library.** TraceX imports the published `psycopg` package as it is installed from PyPI at a pinned version. It is not patched, forked or vendored into this repository, and TraceX is not a derivative work of it. The LGPL lets a program of any licence use such a library.
- **TraceX is run as a service, not distributed.** The LGPL's obligations that could constrain TraceX (let the recipient replace the library and relink or re-run against a modified version, ship the licence text and notices) attach when the program is given to someone else. Running it as a hosted service gives nobody a copy, so those obligations are not triggered today.
- **The binary wheel does not change this.** `psycopg[binary]` bundles its own libpq; it is the same unmodified upstream wheel under the same licence.

**Re-review trigger.** If TraceX is ever distributed (a downloadable build, an on-premise installer, a container image given to a customer or any other copy handed to a third party), this decision must be reviewed again before that happens: the licence text and notices must ship, and the recipient must be able to replace psycopg. Changing the library itself (patching or vendoring it) also needs a new review. The exception in the policy file records this trigger so it is not lost. Regenerate with `python scripts/version_manifest.py generate` after changing a dependency.
