# Known gaps (foundation)

Stated plainly so nothing is assumed to work.

- Rootless OCI isolation backend: not built or tested (no Docker on the build host). Only bubblewrap is tested. 
- Offline OSV-Scanner: not tried. Semgrep is the only registered tool.
- S3 object store adapter: not implemented (local adapter only).
- HTTP API implemented and tested: health, session, login/callback (fake provider), logout, projects, assets, upload intents, scans (Idempotency-Key, get, cancel, report), findings and evidence (locators and digests only), JSON export, model connections (provider "fake" only). Not implemented: GitHub intake (returns 501), real model providers, S3.
- OIDC flow: tested against an in-process fake provider only, not a real identity provider.
- OpenAPI response bodies are mostly undeclared (ADR-013); generated TypeScript types cover paths and request bodies.
- compose.yaml and backend/Dockerfile were written but never run (no Docker daemon). CI only validates the compose file syntax. The worker is not in the compose stack because the sandbox needs bubblewrap on the host.
- apps/web is a shell (project list and creation, API client, 7 unit tests). No upload, scan or report screens yet.
- Licence review: psycopg (LGPL-3.0) needs a human decision before distribution; pgserver declares no licence (test-only). See ADR-012.
- Python lockfile was generated from one environment (Python 3.12, Linux); CI is the first install of it elsewhere.
- Concurrency tests cover scan creation (same key, active limit), finalize and cancel on real PostgreSQL. Upload content PUT, project delete and model-connection races are not covered.
- Playwright E2E and accessibility checks: deferred.
- Project purge job: deferred. Rate limiter is in-process only.
- No model-provider calls. GitHub intake returns 501 once the API exists.
- Dedicated-host verification of the sandbox: not done.
- Isolation tests depend on kernel settings: on Ubuntu 24.04 CI the unprivileged user namespace restriction must be relaxed.
- Limits in configs/limits.json are provisional.
