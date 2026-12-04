# Architecture decision records

ADR-001 to 009 come from the design Blueprint. ADR-010 onward record decisions made while building the foundation.

- 001 Modular monolith with isolated workers
- 002 React SPA + Vite, FastAPI same-origin API
- 003 PostgreSQL durable jobs and scoped relational memory
- 004 Private versioned S3-compatible artifacts
- 005 Deterministic orchestration and policy enforcement
- 006 Independent evaluation repository
- 007 Separate static and dynamic runtimes
- 008 Backend-owned OIDC session (superseded by 015)
- 009 Feature-based modules
- 010 Provisional limits (superseded by 016)
- 011 Schema changes only through migrations
- 012 Pinned dependencies and licence policy (psycopg LGPL-3.0 accepted 2026-12-02)
- 013 OpenAPI contract and generated types
- 014 Align the API shape and the web stack with the Blueprint
- 015 Email and password authentication (deviation from the Blueprint)
- 016 Starting numeric limits (and the rate limiter decision, 2026-12-02)
- 017 Framework scope (accepted 2026-12-02: Express only for R1)
- 018 Hosting and running cost (deferred 2026-12-02 to the last step of the work; nothing in progress waits on it)
- 019 Privacy requirements (partly decided: 48-hour retention of a deleted project, decided 2026-12-02 and confirmed 2026-12-04, then permanent deletion)
- 020 Public benchmark dataset and tool licences
- 021 Password reset delivery over SMTP
- 022 Cursor pagination on every list endpoint
- 023 Code index built on a small lexer, not a full parser
- 024 Stable finding identity and rule-based risk policy
- 025 Secret findings deferred (gate not met)
- 026 Idempotency-Key on every side-effect mutation
- 027 Project purge, and the audit trail outliving the project
- 028 Digest pinning and reuse of stored bytes at upload finalize
- 029 Status, report and export contracts
- 030 Exploit signals, owner override and cross-run finding states
- 031 Specialist profiles, the Analysis Lead as code, the validation policy and the conditional reviewer
- 032 Persisted review activity, checkpoints and partial recovery
- 033 Redaction and model request scope
- 034 A scheduled maintenance pass, and the retention it enforces
- 035 A statement bound on every connection, and what a cancelled statement answers
- 036 Exposure escalation from a declaration the asset owner makes
