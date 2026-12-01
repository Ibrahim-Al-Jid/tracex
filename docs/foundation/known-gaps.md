# Known gaps (foundation)

Stated plainly so nothing is assumed to work.

- Rootless OCI isolation backend: not built or tested (no Docker on the build host). Only bubblewrap is tested. compose.yaml is not written yet.
- Offline OSV-Scanner: not tried. Semgrep is the only registered tool.
- S3 object store adapter: not implemented (local adapter only).
- HTTP API (CTR-001..010), OpenAPI export, generated TypeScript types, frontend shell: not implemented in the first run; planned for the follow-up run.
- OIDC flow: code written, not yet tested against a fake provider.
- CI workflow: written but has never run (no PR existed when written).
- Playwright E2E and accessibility checks: deferred.
- Project purge job: deferred. Rate limiter is in-process only.
- No model-provider calls. GitHub intake returns 501 once the API exists.
- Dedicated-host verification of the sandbox: not done.
- Isolation tests depend on kernel settings: on Ubuntu 24.04 CI the unprivileged user namespace restriction must be relaxed.
- Limits in configs/limits.json are provisional.
