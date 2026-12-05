# Phase 1 never-run checks, run on 5 December 2026

Run by the agent on Ibrahim Hamdy's instruction, on his own GitHub account and his own free OpenRouter keys. No money was spent. Not run in CI. Code under test: `main` at `ea787b2` for the GitHub steps; the drill and the security pass ran on the branch of PR #189 (`d88e857`), which differs from `main` by the tool-errors policy only, and the migration head on it is `0021`.

## Private repository (real GitHub)
- Created `Ibrahim-Al-Jid/tracex-intake-test-private` (private, one README commit) and granted it to installation `188919860` in the browser (installation page, Repository access, saved). The installation API then listed it next to the public `tracex`.
- `backend/tests/test_github_live.py` with that repository as the target: 3 passed. A pinned `HEAD` snapshot of the private repository was fetched with the installation token and normalised twice to identical bytes, and an unknown ref raised `RefNotFound`.

## Suspended installation (real GitHub)
- Suspended by API. `get_installation` reported `suspended`; `list_repositories` and `fetch_snapshot` raised `AccessRevoked`, which the service turns into `409 github_access_revoked` (that mapping is covered offline by `test_github_installations.py`; the HTTP 409 was not driven through a running API here).
- Unsuspended by API in the same minute. The installation was active again, the live tests passed on the private and the public repository, and a snapshot fetch worked. The test repository stays granted, read-only.
- Not done: an uninstall, because it changes the installation id.

## Provider rate limit (real OpenRouter, free tier)
- Key 1, model `nvidia/nemotron-3-ultra-550b-a55b:free`: HTTP 429, `free-models-per-day`, limit 50, remaining 0, reset 00:00 UTC. The gateway maps a 429 to `rate_limited` (`providers.py`), and in the earlier trial every call became `model_unavailable` and the case `unmeasured`, with no crash.
- Key 2 (the vault's "Additional API key"), same model, same minute: HTTP 200, cost 0, 5 tokens. So the two keys have separate daily allowances: the free budget is 50 requests per day per key, 100 per day across the two.

## Backup and restore drill, local, with real rows
- A real scan of the `positive` fixture completed through the API and worker on a scratch Postgres 16.2 (`pgserver`), migrated to `0021`: 50 tables, 56 rows, 34 non-empty tables.
- `scripts/backup_restore_smoke.sh` against it: dump 195,313 bytes, restore into a scratch database, `OK: 50 tables restored with identical row counts`, object store archived and listed (1 file), 0.55 s end to end.
- Label: a local drill on a tiny database. The measured restore time is for this machine and this size and is not an RTO for any host. RPO is set by how often a backup is taken, and none is scheduled, so no RPO was measured.

## Rollback check, local, with real rows
- On the same database: `alembic downgrade -1` gave `0020`, `alembic upgrade head` gave `0021`, and the total row count was 56 before and after. One step only; the data-loss notes for the older downgrades in the manifest are still read from the SQL, not run.

## Security regression pass, partial
- Ran and passed: `test_authorization_matrix.py`, `test_upload_hardening.py`, `test_sandbox_output_links.py`, `test_d7_redaction.py`, `test_r16_redaction_shapes.py`, `test_d7_model_scope.py`, `test_github_installations.py`, `test_github_intake.py`, `test_npm_checks.py` (492 passed), and the bubblewrap isolation suite in `analyzer-runtime/tests` (41 passed, 2 skipped: this host's bubblewrap cannot cap a tmpfs size).
- Not run: the rootless Podman isolation tests (CI runner only, ADR-040), and any third-party or manual penetration test. The invariant-by-invariant map is `docs/security/sec-invariant-test-map.md`: it finds real gaps (SEC-004 prompt injection, SEC-002 forged tool request, SEC-010 authorization outage). The full backend suite did not finish on this box in the time limit; CI runs it.
- This is evidence for AppSec to review. It is not the AppSec checklist and says nothing about unresolved critical issues beyond "none found by these tests".
