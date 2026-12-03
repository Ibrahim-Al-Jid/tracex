# Foundation versus R1: the boundary

Read this before starting R1. Everything built in this repository so far is **stage zero scope**. Stage zero is our own addition: it covers and extends the Blueprint's P1 foundation package, and the Blueprint files are referenced, not rewritten. R1 starts clean and replaces or extends what is here; nothing below is counted against R1 to R6.

Stage 0 (foundation) contains a **reference spike**: a thin, working slice through every layer, built so the foundation could prove its acceptance criteria (schema, isolation, generated types, an end-to-end run). **It is not finished R1 work.** It is deliberately minimal, and R1 is expected to replace or extend it. Files in the spike carry a `REFERENCE SPIKE` comment on their first line.

## Reference spike (stage zero scope; R1 replaces or extends it)
| Area | What exists | Where |
| --- | --- | --- |
| Projects, assets | create, list, get, rename, delete; asset create and list | `backend/src/tracex/api/routes_projects.py` |
| Uploads | upload intents, content PUT, finalize with archive validation | `routes_uploads.py` |
| Scans | create with Idempotency-Key, list, status, cancel, report | `routes_scans.py` |
| Idempotency-Key | required on every side-effect mutation, replay and 409 conflict (ADR-026) | `api/idempotency.py` |
| Findings, evidence, export, model connections | read endpoints, JSON export, model connection routes extended by the [R1.3 gateway](model-gateway.md) | `routes_extra.py` |
| Pipeline and worker | ZIP to sandboxed Semgrep to evidence, finding, coverage, report; one job at a time | `modules/reviews/pipeline.py`, `worker/main.py` |
| Analyser rule | one Semgrep rule: Express session cookie `secure: false` (CWE-614) | `rules/configuration/`, `capabilities/`, `knowledge/` |
| Web screens | home with sign-in, projects list and create, project overview, settings (model connections) | `apps/web/src/pages`, `features/projects`, `features/models` |
| Benchmark | harness works; rules cover none of its weakness classes (40 of 223 cases scanned) | `evaluation/` |

## Foundation (keep and build on; not spike)
- Database schema (42 tables), frozen migrations 0001 to 0003, immutability triggers, migration tests.
- Authentication and sessions: email and password, lockout, reset tokens, session rotation, CSRF and Origin checks, audit of denials (ADR-015). Password reset delivery is SMTP (ADR-021) with a development log channel and a startup refusal outside development without a relay.
- Authorization (cross-account 404s), error shape, request ids, security headers, rate limiter (counters in PostgreSQL since R1.1, ADR-016), log redaction, limits loader.
- Sandbox runner (bubblewrap) with negative tests, durable job leases with fencing, object and secret stores (local adapters only), ZIP validation and snapshots.
- OpenAPI contract export, generated TypeScript types, drift tests; version and licence manifest; CI; ADR-001 to 020.

## Does not exist at all (R1 must build it)
GitHub intake (returns 501), live provider verification evidence, S3 adapter, rootless OCI isolation backend, offline OSV scanning, email delivery, email verification, MFA, additional weakness rules.

## Built in R1.1 (not foundation)
- Cursor pagination (A1, ADR-022), the authorization matrix (A5), Idempotency-Key on every side-effect mutation (A2, ADR-026), the project purge job (A3, ADR-027) and upload finalize hardening (A4, ADR-028), with migration 0005: `api/idempotency.py`, `security/authz_matrix.py`, `modules/projects/purge.py`, `worker/purge.py`, `api/routes_uploads.py`.
- The web half, B1 to B6 (owner 2), merged in pull requests #90, #94, #95, #97, #98 and #100: the token layer and primitives under `apps/web/src/styles/index.css` and `apps/web/src/components/ui`; the app shell with a navigation rail, a mobile drawer and a skip link; the Cmd/Ctrl+K project switcher; the projects screen and create-project form; upload with the real intent, content and finalize contract and a browser-computed SHA-256 digest; the project workspace with snapshots and scan history; the scan screen with its three stages and cancel; the report screen built only from the stored report body, with its export; model connection settings; axe automation over the four signed-in screens; and five Playwright journeys in their own `web-e2e` CI job.

## Decisions R1 depends on (state on 2 Dec 2026)
- ADR-017 framework scope: **decided**, Express only for R1.
- ADR-019 privacy: deletion **decided** (48-hour restore window, then permanent deletion); model-provider data flow, other retention periods, backups, region and privacy rules are still open.
- ADR-018 hosting and cost: **deferred** by the product owner until the project is complete; its questions stay open.
- psycopg LGPL-3.0: **accepted** (ADR-012), re-review before any distribution.
- Rate limiter: counters moved to PostgreSQL (ADR-016).
