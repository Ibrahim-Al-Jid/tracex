# Changelog

## Unreleased: engineering foundation
- R1 database schema (42 tables) with frozen migrations, immutability triggers and tests.
- Analysis isolation spike (bubblewrap) with negative tests; runner never reports ok when the sandbox or declared output is missing.
- Durable job leases with fencing.
- Tool, capability, rule and weakness registry with dangling-reference checks.
- ZIP validation, deterministic snapshots, immutable local object store, log redaction, rate limiter, sessions.
- End-to-end worker spike: ZIP to sandboxed Semgrep to evidence, finding, coverage and report.
- API core: app factory, request id, security headers, error shape, session auth, CSRF and Origin checks, cross-account 404s, audit of denials (written in a separate transaction), projects create/list/get/delete.
- Assets, upload intents (size and digest checked, no reuse after finalize, archive validation on finalize), scans with Idempotency-Key, cancel, report; full API to worker to report flow tested.
- Lint (ruff) and mypy clean and enforced in CI; Semgrep installed in CI so the e2e test runs there.
- OIDC code flow with PKCE, state and nonce, tested against a fake provider.
- Evaluation scaffold (scoring and synthetic manifests).
- ADR-001 to 011, known gaps.
- Model connections (fake provider, secrets only through the secret store, never in responses, logs, audit or DB rows), findings and evidence endpoints, JSON export; login and callback routes with session rotation; worker and API entrypoints.
- OpenAPI contract export with drift test; apps/web shell (Vite, React, TypeScript) with generated types, API client and tests.
- Pinned Python lock, npm lock, version and licence manifest with drift check; compose.yaml and Dockerfile (unrun); ADR-012, ADR-013.
- API split into route modules (auth, projects, uploads, scans, extra) with a shared Deps object; OpenAPI output verified byte-identical.
- Concurrency tests on real PostgreSQL. They found a real race: the active-scan limit could be exceeded by parallel requests (8 admitted, limit 1). Fixed by locking the account row during scan creation.
- Blueprint alignment (ADR-014): API moved to /v1 and /auth with the CTR-001..010 shapes (upload-intents and artifacts/finalize at project level, scans list/status/evidence, project rename, asset and artifact lists); model-connection states are pending_verification, ready, unavailable, revoked; web app moved to React Router, Tailwind, shadcn-style primitives, TanStack Query, React Hook Form and Zod with the feature folder layout; generated types now in src/generated; OpenAPI, types, manifest, tests and docs regenerated together.
