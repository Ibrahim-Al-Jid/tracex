# Security regression review (F5)

Written 4 Dec 2026 against main at `4748ac3`. This is a review, not a decision record. It lists what was read, what is
covered by a test, what was fixed, and what is left as a finding for the owners to decide. Nothing here changes
behaviour except the secret store fix listed first.

## Fixed in this change set

- **Local secret store, empty name.** `secret://` with no name resolved to the store directory and raised
  `IsADirectoryError` (a 500 path). It is now refused as an invalid reference. Files are also created 0600 from the
  first byte through a temporary file and rename, and the directory is held at 0700.
  Tests: `backend/tests/test_secret_store_hardening.py`.

## Reviewed, no change needed

- **Rate limiter.** Postgres-backed, so the counts survive a restart and are shared by every API process. It fails
  closed (503) when the database cannot answer, instead of letting traffic through. `X-Forwarded-For` is honoured only
  from `TRACEX_TRUSTED_PROXIES`, so a client cannot choose its own address.
- **Log redaction.** Covered by `test_d7_redaction.py` and `test_r16_redaction_shapes.py`.
- **Licences.** Enforced by `scripts/version_manifest.py` in CI against `configs/licence-policy.json`, with the
  decisions logged in `licence-decisions.md`. Semgrep runs only TraceX's own rules, which keeps the registry rules
  licence out of the product.

## Findings left for the owners

1. **Secret store key derivation.** The key is one SHA-256 of a fixed label plus the session secret
   (`infrastructure/secrets/store.py`). There is no salt or work factor, which is acceptable only because the session
   secret is a long random value. The consequence that matters: **rotating the session secret makes every stored
   secret unreadable**, and the session secret has two jobs (sessions and this key). Fixing it means a separate
   `TRACEX_SECRET_STORE_KEY` and a re-encrypt step for existing files, so it is not done here. Until then, treat the
   session secret as not rotatable once secrets are stored. The AWS store option avoids the problem.
2. **Unpinned base images.** `backend/Dockerfile` uses `python:3.12-slim` and the web image an nginx tag. A tag
   moves. Pin by digest, and let a dated PR move the digest: nothing in the project waits on a host for it. The database image is the
   exception: CI and the compose file name `postgres:16.16`, the patch release the suite runs against, so a floating
   major cannot change the server under a green run.
   The images are now scanned (`scripts/image_scan.sh`, CI job `image-scan`, report only; the `image-scan` job prints the findings and fails nothing), which
   shows what a pin would be worth: the first run listed fixable HIGH and CRITICAL findings in all four, the
   most in `nginx:1.27-alpine`, which the web image has since left for `1.30-alpine`. The scan does not pin anything.
   The tools themselves (Semgrep, OSV-Scanner, the advisory snapshot) are already pinned and checked in CI.
3. **Backup retention is declared, not enforced.** `backup_retention_days` (35) is validated in
   `core/limits.py` but nothing creates or prunes backups. Deleted-project retention is a separate, decided and
   enforced setting: `project_purge_grace_seconds` is 48 hours (ADR-019), and the `maintenance` service purges after it.
   Backups are not covered by that decision, so a deleted project can outlive 48 hours inside a backup until a backup
   retention period is decided and enforced.
4. **Required checks.** Branch protection requires 5 of the 8 CI jobs. `web-e2e`, `web-e2e-real` and
   `migration-rollback` run but do not block a merge. Read from the public API on 4 Dec 2026 (classic protection on
   `main`, GitHub Actions app). Whether strict mode is on was not visible. Changing it is a repository settings
   action for the owner. The new `image-scan` job is not required either.

## Not reviewed

Anything that needs running infrastructure: TLS and cookie flags on a real host, the container build and runtime
limits, the analyzer sandbox on its target host (F4).
