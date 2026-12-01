# Known gaps (foundation)

Stated plainly so nothing is assumed to work.

- Rootless OCI isolation backend: not built or tested (no Docker on the build host). Only bubblewrap is tested. 
- Offline OSV-Scanner: not tried. Semgrep is the only registered tool.
- S3 object store adapter: not implemented (local adapter only).
- HTTP API (Blueprint paths: /v1, /auth; ADR-014) implemented and tested: health, session, login/callback (fake provider), logout, projects (create, list, get, rename, delete), assets (create, list), upload intents, artifacts (finalize, list), scans (create with Idempotency-Key, list, get, status, cancel, report), findings, evidence (locators and digests only), findings and evidence (locators and digests only), JSON export, model connections (provider "fake" only). Not implemented: GitHub intake (returns 501), real model providers, S3.
- OIDC flow: tested against an in-process fake provider only, not a real identity provider.
- OpenAPI response bodies are mostly undeclared (ADR-013); generated TypeScript types cover paths and request bodies.
- compose.yaml and backend/Dockerfile were written but never run (no Docker daemon). CI only validates the compose file syntax. The worker is not in the compose stack because the sandbox needs bubblewrap on the host.
- apps/web follows the Blueprint stack (ADR-014): React Router, Tailwind, shadcn-style primitives, TanStack Query, React Hook Form and Zod. Screens: home, projects (list, create), project overview, settings (model connections). 15 unit tests. There are no upload, scan or report screens: those belong to R1, not to the foundation. Recharts, Lucide, Zustand, Motion and Monaco are not added because nothing uses them yet. shadcn components were copied in by hand (button, input, label), not generated with the shadcn CLI.
- Blueprint contracts not met yet: pagination is limit/offset, the Blueprint says cursor; Idempotency-Key is enforced on scan creation only, the Blueprint asks for it on all side-effect mutations; GET/POST /v1/github/installations and GET P/repositories are absent (GitHub intake is R1 work); the Blueprint does not list the upload PUT step, so that route is an addition.
- Web has no accessibility automation or browser E2E. NFR-004 (WCAG 2.2 AA) is not verified; only labelled forms and alert roles are covered by unit tests.
- Licence review: psycopg (LGPL-3.0) needs a human decision before distribution; pgserver declares no licence (test-only). See ADR-012.
- Python lockfile was generated from one environment (Python 3.12, Linux); CI is the first install of it elsewhere.
- Concurrency tests cover scan creation (same key, active limit), finalize and cancel on real PostgreSQL. Upload content PUT, project delete and model-connection races are not covered.
- Playwright E2E and accessibility checks: deferred.
- Project purge job: deferred. Rate limiter is in-process only.
- No model-provider calls. GitHub intake returns 501 once the API exists.
- Dedicated-host verification of the sandbox: not done.
- Isolation tests depend on kernel settings: on Ubuntu 24.04 CI the unprivileged user namespace restriction must be relaxed.
- Limits in configs/limits.json are provisional.
- CI flake: on the Blueprint-alignment push, the two real-Semgrep end-to-end tests (tests/test_pipeline_e2e.py positive and clean) failed once in CI with a tool exit code outside the accepted set, then passed on re-run with identical code. Cause not found: the failure detail (tool stderr) was not logged. Diagnostics to log it are committed locally and not yet pushed.
