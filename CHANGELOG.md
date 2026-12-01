# Changelog

## Unreleased: engineering foundation
- R1 database schema (42 tables) with frozen migrations, immutability triggers and tests.
- Analysis isolation spike (bubblewrap) with negative tests; runner never reports ok when the sandbox or declared output is missing.
- Durable job leases with fencing.
- Tool, capability, rule and weakness registry with dangling-reference checks.
- ZIP validation, deterministic snapshots, immutable local object store, log redaction, rate limiter, sessions.
- End-to-end worker spike: ZIP to sandboxed Semgrep to evidence, finding, coverage and report.
- Evaluation scaffold (scoring and synthetic manifests).
- ADR-001 to 011, known gaps.
