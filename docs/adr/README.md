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
- 012 Pinned dependencies and licence policy
- 013 OpenAPI contract and generated types
- 014 Align the API shape and the web stack with the Blueprint
- 015 Email and password authentication (deviation from the Blueprint)
- 016 Starting numeric limits
- 017 Framework scope (DRAFT, needs human decision)
- 018 Hosting and running cost (DRAFT, needs human decision)
- 019 Privacy requirements (DRAFT, needs human decision)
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
