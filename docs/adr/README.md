# Architecture decision records

ADR-001 to 009 come from the design Blueprint. ADR-010 onward record decisions made while building the foundation.

The web application moved to `frontend/` on 7 December 2026. The ADRs that name the old location keep it, because they record what was true when they were written; this line is the index's note of the move.

**Vacant numbers: 006, 020 and 039.** Those three records were removed on 5 December 2026 by the phase restructure (`e32bdff2`), together with the evaluation work they governed: 006 (an independent evaluation repository), 020 (the benchmark dataset and its licences) and 039 (the R1.4 corpus feasibility decision). The numbers are left vacant rather than reused, so a reference to ADR-020 in an old commit still means what it meant. Nothing in the tree cites them now; the restructure is the record of why they are gone.

**Vacant numbers: 006, 020 and 039.** All three were written and then deleted; none of them was skipped. `006-independent-evaluation-repository.md` and `020-benchmark-dataset-and-licences.md` came in with stage zero (`6c64f7c`), `039-r1-4-corpus-feasibility-decision.md` in `de467c5`, and the phase restructure removed all three on 5 December 2026 (`e32bdff2`) together with the evaluation and release work they governed: an independent evaluation repository, the benchmark dataset and its licences, and the R1.4 corpus feasibility decision.

The numbers stay vacant rather than being reused, so a reference to ADR-020 in an old commit still means what it meant, and nothing is renumbered to close a gap. Nothing in the tree cites them now; the restructure and this note are the record of why they are gone, and the next decision takes 041.

- 001 Modular monolith with isolated workers
- 002 React SPA + Vite, FastAPI same-origin API
- 003 PostgreSQL durable jobs and scoped relational memory
- 004 Private versioned S3-compatible artifacts
- 005 Deterministic orchestration and policy enforcement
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
- 017 Framework scope (accepted 2026-12-02: Express only for Phase 1)
- 018 Hosting and running cost (placed in Phase 6 on 2026-12-02 as O2-O4; nothing in progress waits on it)
- 019 Privacy requirements (partly decided: 48-hour retention of a deleted project, decided 2026-12-02 and confirmed 2026-12-04, then permanent deletion)
- 021 Password reset delivery over SMTP
- 022 Cursor pagination on every list endpoint
- 023 Code index built on a small lexer, not a full parser
- 024 Stable finding identity and rule-based risk policy
- 025 Secret findings (gate not met); amended 2026-12-04: placed in Phase 6 under X1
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
- 037 Which model connection a scan runs with (named per scan), and the review seam
- 038 Tool-result cache (proposed 2026-12-04, Phase 1.6; default off)
- 040 A rootless Podman backend for the analyzer runner
