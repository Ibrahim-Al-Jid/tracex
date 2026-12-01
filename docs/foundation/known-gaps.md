# Known gaps (foundation)

Stated plainly so nothing is assumed to work.

- Rootless OCI isolation backend: not built or tested (no Docker on the build host). Only bubblewrap is tested. compose.yaml is not written yet.
- Offline OSV-Scanner: not tried. Semgrep is the only registered tool.
- S3 object store adapter: not implemented (local adapter only).
- HTTP API: only health, session, logout and projects (create, list, get, delete) exist. Assets, uploads, artifacts, model connections, scans, report and export endpoints (CTR-003..010 and the rest of CTR-001..002) are not implemented. No OpenAPI export, generated TypeScript types or frontend shell yet.
- OIDC flow: tested against an in-process fake provider only, not a real provider. The HTTP login and callback routes are not wired yet.
- The end-to-end Semgrep pipeline test is not in CI (needs Semgrep installed at /tmp/sg); it was run locally only.
- Ruff reports about 90 style findings; the CI lint step does not fail the build yet.
- CI workflow: written but has never run (no PR existed when written).
- Playwright E2E and accessibility checks: deferred.
- Project purge job: deferred. Rate limiter is in-process only.
- No model-provider calls. GitHub intake returns 501 once the API exists.
- Dedicated-host verification of the sandbox: not done.
- Isolation tests depend on kernel settings: on Ubuntu 24.04 CI the unprivileged user namespace restriction must be relaxed.
- Limits in configs/limits.json are provisional.
