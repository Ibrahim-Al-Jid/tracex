# Changelog

## Unreleased: engineering foundation
- R1 database schema (42 tables) with frozen migrations, immutability triggers and tests.
- Analysis isolation spike (bubblewrap) with negative tests; runner never reports ok when the sandbox or declared output is missing.
- Durable job leases with fencing.
- Tool, capability, rule and weakness registry with dangling-reference checks.
- ZIP validation, deterministic snapshots, immutable local object store, log redaction, rate limiter, sessions.
- End-to-end worker spike: ZIP to sandboxed Semgrep to evidence, finding, coverage and report.
- API core: app factory, request id, security headers, error shape, session auth, CSRF and Origin checks, cross-account 404s, audit of denials (written in a separate transaction), projects create/list/get/delete.
- OIDC code flow with PKCE, state and nonce, tested against a fake provider.
- Evaluation scaffold (scoring and synthetic manifests).
- ADR-001 to 011, known gaps.
