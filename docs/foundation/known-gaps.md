# Known gaps (foundation)

Stated plainly so nothing is assumed to work.

- Rootless OCI isolation backend: not built or tested (no Docker on the build host). Only bubblewrap is tested. 
- Offline OSV-Scanner: not tried. Semgrep is the only registered tool.
- S3 object store adapter: not implemented (local adapter only).
- HTTP API (Blueprint paths: /v1, /auth; ADR-014) implemented and tested: health, session, register, login (email and password), password reset request and confirm, logout, projects (create, list, get, rename, delete), assets (create, list), upload intents, artifacts (finalize, list), scans (create with Idempotency-Key, list, get, status, cancel, report), findings, evidence (locators and digests only), findings and evidence (locators and digests only), JSON export, model connections (provider "fake" only). Not implemented: GitHub intake (returns 501), real model providers, S3.
- Authentication (ADR-015) is email and password: argon2id, lockout, reset tokens and session rotation are implemented and tested. Password reset delivery is SMTP (ADR-021): configured relay outside development, server log in development, and the app refuses to start outside development without a relay. Gaps: no retry queue, no bounce handling, no DKIM/SPF setup, no web reset-confirm screen, no email verification, registration reveals whether an email exists (409), per-account lockout allows a 15-minute denial of service on a known address, rate limiter is in-process, no MFA, no breached-password check, the web app has no reset-confirm screen.
- Benchmark (ADR-020): the OpenSSF CVE Benchmark is vendored and wired in. 218 of 223 sources fetched; 5 unavailable (3 return 404, 2 over the size cap). Only the first 40 cases were scanned (39 with sources): 0 had a CWE the rules cover, 0 findings. The remaining cases were not scanned. This is not a quality score.
- Decisions still open: ADR-017 (framework scope), ADR-018 (hosting cost), ADR-019 (privacy) are drafts; psycopg LGPL-3.0 before distribution.
- OpenAPI response bodies are mostly undeclared (ADR-013); generated TypeScript types cover paths and request bodies.
- Docker: compose.yaml, the API and web Dockerfiles and the CI docker job build both images, bring the stack up, smoke-test it over HTTP through the web container (health, register, log in, session), stop it, start it again and confirm the data survived. Verified in CI on a Linux runner (run 17).. Not verified: the PowerShell scripts on Windows (never executed) and the shell scripts themselves. The worker is not in the stack. Exactly what is verified: docs/foundation/docker.md.
- apps/web follows the Blueprint stack (ADR-014): React Router, Tailwind, shadcn-style primitives, TanStack Query, React Hook Form and Zod. Screens: home, projects (list, create), project overview, settings (model connections). 20 unit tests. There are no upload, scan or report screens: those belong to R1, not to the foundation. Recharts, Lucide, Zustand, Motion and Monaco are not added because nothing uses them yet. shadcn components were copied in by hand (button, input, label), not generated with the shadcn CLI.
- Blueprint contracts not met yet: pagination is limit/offset, the Blueprint says cursor; Idempotency-Key is enforced on scan creation only, the Blueprint asks for it on all side-effect mutations; GET/POST /v1/github/installations and GET P/repositories are absent (GitHub intake is R1 work); the Blueprint does not list the upload PUT step, so that route is an addition.
- Web has no accessibility automation or browser E2E. NFR-004 (WCAG 2.2 AA) is not verified; only labelled forms and alert roles are covered by unit tests.
- Licence review: psycopg (LGPL-3.0) needs a human decision before distribution; pgserver declares no licence (test-only). See ADR-012.
- Python lockfile was generated from one environment (Python 3.12, Linux); CI is the first install of it elsewhere.
- Concurrency tests cover scan creation (same key, active limit), finalize and cancel on real PostgreSQL. Upload content PUT, project delete and model-connection races are not covered. Two purge workers racing one project are serialised by the row lock, but that race has no test of its own.
- Playwright E2E and accessibility checks: deferred.
- Upload finalize (ADR-025): the digest and size are recomputed from the stored bytes, the approved ZIP limits are enforced
  with one negative test per rejection, an intent from another project or account answers 404, and identical bytes are stored
  once per project and reused. Not covered: an upload abandoned between the content PUT and finalize keeps its bytes until
  the project is purged, because nothing sweeps expired intents (`temp_upload_ttl_seconds` only stops an expired intent
  from being used).
- Rate limiter is in-process only. Project purge: built (`modules/projects/purge.py`, one pass per invocation with
  `python -m tracex.worker.purge`), but the schedule that runs it is the operator's: nothing in `compose.yaml` calls it yet.
  The grace period before a deleted project is purged is `project_purge_grace_seconds` (24 h, ADR-016) and the privacy
  decision (ADR-019) still owns the real deletion period. Audit and security events survive a purge with their project
  reference cleared, so `audit_retention_days` (still unenforced) also applies to them.
- No model-provider calls. GitHub intake returns 501 once the API exists.
- Dedicated-host verification of the sandbox: not done.
- Isolation tests depend on kernel settings: on Ubuntu 24.04 CI the unprivileged user namespace restriction must be relaxed.
- Limits in configs/limits.json are starting values with reasoning in ADR-016; token, model-call, wall-time and retention values have no real-workload evidence.
- Declared-but-not-enforced limits (13 of them, listed in ADR-016 and in `_unenforced` in configs/limits.json): model_eligible_file_bytes, openapi_or_policy_bytes, observations_max_bytes, observations_max_records, analyzer_tasks_per_review, model_calls_per_review, total_tokens_per_review, review_wall_seconds, raw_diagnostic_ttl_seconds, audit_retention_days, backup_retention_days, heartbeat_stale_seconds, queue_age_alert_seconds. They are validated on load and never read, so no retention, model budget or intake size is actually applied. Do not assume otherwise.
- RESOLVED (mechanism proven, CI variance not proven; see CHANGELOG): the Semgrep CI flake below. Old note: on the Blueprint-alignment push, the two real-Semgrep end-to-end tests (tests/test_pipeline_e2e.py positive and clean) failed once in CI with a tool exit code outside the accepted set, then passed on re-run with identical code. Cause not found: the failure detail (tool stderr) was not logged. Diagnostics (exit code and stderr tail) are now logged on failure; the cause is still unknown.
- Evaluation scope: the committed 14-case benchmark subset is chosen by weakness class, not sampled, so its numbers are a
  feasibility and regression signal and not a detection rate over the 223-case benchmark. No case in the benchmark has the one
  weakness class the registered rules cover (CWE-614), so both scopes currently report 0 in-scope cases and 0 findings.
