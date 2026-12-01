# Known gaps (foundation)

Stated plainly so nothing is assumed to work.

- Rootless OCI isolation backend: not built or tested (no Docker on the build host). Only bubblewrap is tested. compose.yaml is not written yet.
- Offline OSV-Scanner: not tried. Semgrep is the only registered tool.
- S3 object store adapter: not implemented (local adapter only).
- HTTP API implemented and tested: health, session, logout, projects, assets, upload intents + content + finalize, scans (create with Idempotency-Key, get, cancel, report). Not implemented: model connections, findings/evidence listing, JSON export endpoint, GitHub intake (501 planned), login/callback routes, OpenAPI export and generated TypeScript types, frontend shell. Route handlers still live in one module (api/app.py).
- OIDC flow: tested against an in-process fake provider only, not a real provider. The HTTP login and callback routes are not wired yet.
- CI workflow: written but has never run (no PR existed when written).
- Playwright E2E and accessibility checks: deferred.
- Project purge job: deferred. Rate limiter is in-process only.
- No model-provider calls. GitHub intake returns 501 once the API exists.
- Dedicated-host verification of the sandbox: not done.
- Isolation tests depend on kernel settings: on Ubuntu 24.04 CI the unprivileged user namespace restriction must be relaxed.
- Limits in configs/limits.json are provisional.
