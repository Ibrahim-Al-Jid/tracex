# ADR-012: Pinned dependencies and licence policy

Status: accepted (foundation)

## Context
The Blueprint requires exact versions, lockfiles and a licence review before any dependency is relied on.

## Decision
- Python: backend/requirements.lock pins the full resolved closure of backend/pyproject.toml; CI installs with it as a constraint file.
- Web: apps/web/package-lock.json with exact versions in package.json; CI uses `npm ci`.
- Tools: the Semgrep version is pinned in the CI workflow.
- docs/foundation/version-manifest.json lists every version and licence. `python scripts/version_manifest.py` fails on drift between manifest, lock files and CI pins, and on any licence outside configs/licence-policy.json that has no recorded review.
- Licences come from package metadata. This is a first filter, not legal review.

## Consequences
Three dependencies are recorded as exceptions or open items (see configs/licence-policy.json): psycopg (LGPL-3.0, needs a human decision before distribution) and pgserver (no licence in metadata, test-only). Regenerate with `python scripts/version_manifest.py generate` after changing a dependency.
