# Changelog

## Unreleased: R1.2 deterministic source pipeline
- Code index (TRX-24, ADR-022): zero-dependency JS/TS lexer, file inventory with parse state and reason, symbols with spans, imports, Express routes and middleware, handler and mount edges, unresolved edges with reasons, parser errors recorded; persisted per snapshot and summarised in the report. New limit `code_index_max_file_bytes`.

## Unreleased: engineering foundation
- Password reset delivery over SMTP (ADR-021): `TRACEX_SMTP_*` configuration, one plain-text message carrying the link, the development log channel kept for local work, and a refusal to start outside development when no relay is configured. Tested against a real local SMTP server; 8 new tests.
- R1 database schema (42 tables) with frozen migrations, immutability triggers and tests.
- Analysis isolation spike (bubblewrap) with negative tests; runner never reports ok when the sandbox or declared output is missing.
- Durable job leases with fencing.
- Tool, capability, rule and weakness registry with dangling-reference checks.
- ZIP validation, deterministic snapshots, immutable local object store, log redaction, rate limiter, sessions.
- End-to-end worker spike: ZIP to sandboxed Semgrep to evidence, finding, coverage and report.
- API core: app factory, request id, security headers, error shape, session auth, CSRF and Origin checks, cross-account 404s, audit of denials (written in a separate transaction), projects create/list/get/delete.
- Assets, upload intents (size and digest checked, no reuse after finalize, archive validation on finalize), scans with Idempotency-Key, cancel, report; full API to worker to report flow tested.
- Lint (ruff) and mypy clean and enforced in CI; Semgrep installed in CI so the e2e test runs there.
- (Replaced, see below) OIDC code flow.
- Evaluation scaffold (scoring and synthetic manifests).
- ADR-001 to 011, known gaps.
- Model connections (fake provider, secrets only through the secret store, never in responses, logs, audit or DB rows), findings and evidence endpoints, JSON export; login and callback routes with session rotation; worker and API entrypoints.
- OpenAPI contract export with drift test; apps/web shell (Vite, React, TypeScript) with generated types, API client and tests.
- Pinned Python lock, npm lock, version and licence manifest with drift check; compose.yaml and Dockerfile (unrun); ADR-012, ADR-013.
- API split into route modules (auth, projects, uploads, scans, extra) with a shared Deps object; OpenAPI output verified byte-identical.
- Concurrency tests on real PostgreSQL. They found a real race: the active-scan limit could be exceeded by parallel requests (8 admitted, limit 1). Fixed by locking the account row during scan creation.
- Blueprint alignment (ADR-014): API moved to /v1 and /auth with the CTR-001..010 shapes (upload-intents and artifacts/finalize at project level, scans list/status/evidence, project rename, asset and artifact lists); model-connection states are pending_verification, ready, unavailable, revoked; web app moved to React Router, Tailwind, shadcn-style primitives, TanStack Query, React Hook Form and Zod with the feature folder layout; generated types now in src/generated; OpenAPI, types, manifest, tests and docs regenerated together.
- Authentication moved from OIDC to email and password (ADR-015, user decision): argon2id, per-account lockout, reset token flow (delivery is a documented gap), session rotation; migration 0003; web sign-in, register and reset-request form; OIDC code and tests removed; 21 new backend tests and 5 web tests.
- ADR-016 (starting limits), ADR-017/018/019 (drafts needing a human decision), ADR-020 (benchmark and licences); licence record for Semgrep, rules and dataset in the manifest.
- OpenSSF CVE Benchmark vendored (MIT metadata, pinned commit) with an offline harness, fetch tool and tests; first 40 cases scanned.
- Docker: web image with nginx proxy, compose with healthchecks, start/stop scripts (PowerShell and shell), docs/foundation/docker.md; root README rewritten. Untested on a Docker host.
- Removed tracked egg-info files from git.
- Password reset delivery default: dev-only log of the token when TRACEX_ENVIRONMENT=development, discarded otherwise (owner's call); tested for development, production, staging and empty.
- Reference spike labelled in code and docs: `REFERENCE SPIKE` first line in the spike files, `docs/foundation/r1-boundary.md`, and a README section. Everything built is attributed to stage zero; R1 starts clean.
- CI docker job: builds both images, `compose up --wait`, HTTP smoke test through the web container (health, register, log in, session), stop and start again with a data check, then teardown. Passed in CI on the Linux runner (run 17, 1m 16s).
- The first docker CI run caught a real defect: the API image copied a `policies/` directory that only existed as empty folders on the authoring host and was never committed, so the image build failed. The copy was removed; nothing reads it.

## Semgrep flake investigation (1 Dec 2026)
- Reproduced the exact signature (exit code 2, empty stderr, about 2 s, no signal) deterministically by lowering the address-space ceiling: Semgrep 1.187.0 fails at 2.4 GB and passes at 2.6 GB. Without `--quiet` the hidden message is "semgrep-core exited with 1!". Other limits fail differently and visibly (process limit: bwrap namespace error; CPU limit: exit 152; wall clock: timeout), so they are ruled out as the cause of that signature.
- Not proven: why a 4 GiB ceiling was crossed intermittently on the CI runner. The measured floor on the authoring host is about 2.6 GB, which leaves headroom, so CI's footprint must vary (candidate: more CPU cores on the runner). That was not measured on a runner.
- Fix: ceiling raised to 8 GiB (about 3 times the floor, ADR-016); `--quiet` removed so the tool explains its own failure; runner and dispatcher now record signal, peak RSS, elapsed time and the memory limit with every failure; two tests (headroom over the measured floor, and starvation is reported with the tool's own message).
- R1.2 rule packs (C2): `rules/configuration/` now holds four Express rules (WK-001, WK-014 HttpOnly false CWE-1004, WK-015 unconditional errorhandler CWE-215, WK-016 `cors` origin: true with credentials CWE-942), each with a weakness record, a capability pinned to the Semgrep version, a TypeScript and a JavaScript positive fixture and a clean fixture. Rule packs have a `manifest.json` (file digests, rule ids; `python scripts/rules_manifest.py` regenerates it). The registry rejects digest mismatches, unlisted or missing rule files, duplicate ids, wrong tool-version pins, missing fixtures and one-way references, and computes a capability digest that includes the tool version (stored as the tool run's config digest). All four checks are `experimental`. ADR-017 is still undecided: the packs assume Express only.
- R1.2 applicability and exclusions (C6): checks are applicable only when the package they cover is declared in a `package.json` or imported; otherwise the coverage record is `not_applicable` with the reason. `node_modules` and minified bundles are excluded with a reason, listed in the report (`exclusions`, `not_applicable`). The old `not_executed` coverage state, which the schema does not allow, is now `failed`.
- R1.2 ignored-settings fix (C6): the first version of the new test failed against the spike. A `.semgrepignore` inside the uploaded repository hid every file (zero files scanned, a clean-looking result) and a `nosemgrep` comment suppressed findings. Semgrep is now given each target file explicitly (the runner validates the list) and `--disable-nosem`; `.gitignore`, `.semgrep.yml`, `.semgrep/` and nested ignore files are covered by the same test.
