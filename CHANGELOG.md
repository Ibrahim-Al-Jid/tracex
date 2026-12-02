# Changelog

## Unreleased: R1.2 npm checks beyond Express (owner 3)
- C6 follow-up: three more reviewed checks in the internal-checks tool (now version 2), each with a weakness record, a capability, positive and clean fixtures, and coverage: WK-017 dependency from a git, URL, path or shorthand source (package.json), WK-018 a lockfile that resolves a package over http:// or git:// (package-lock, npm-shrinkwrap, yarn.lock, pnpm-lock), WK-019 `.npmrc` with strict-ssl=false or an http:// registry. Results carry a file and line only, never the line itself (so a token next to a flagged setting is never copied). All are `experimental`, so findings are `needs_review`.

## Unreleased: R1.2 yarn.lock and pnpm-lock.yaml inventory (owner 3)
- C4 follow-up: the dependency inventory now reads `yarn.lock` (classic and Berry) and `pnpm-lock.yaml` (v5 to v9, peer suffixes stripped, git and tarball sources skipped) as well as `package-lock.json`, so the report counts packages from every lockfile OSV-Scanner matches. Malformed or unsupported files are counted as unparsable instead of failing the run. The report limitation now reads "resolved packages" (was "resolved npm packages").

## Unreleased: R1.2 wider advisory snapshot (owner 3)
- C4 follow-up: the pinned OSV snapshot grew from a 10-record seed to 531 reviewed GHSA advisories for 80 Express-relevant packages (`npm-2026-12-02`, 1.1 MB zip, digest in `SNAPSHOT.json`), built with `scripts/advisory_snapshot.py build` from api.osv.dev and verified offline in CI. Real data changed two fixtures: lodash 4.17.20 now matches four advisories (was two) and the clean fixture is lodash 4.18.1, because 4.17.21 still matches two newer lodash advisories.

## Unreleased: R1.2 exploit signals, owner override and finding states (owner 3)
- C5 (rest, ADR-030): pinned CISA KEV and FIRST EPSS signals for the CVEs of the advisory snapshot (`knowledge/advisories/exploit-signals/SIGNALS.json`, built by `scripts/exploit_signals.py`, verified offline). Risk policy `risk-policy-2`: a signal only raises a priority (KEV gives P0, EPSS 0.5 or more gives at least P1, 0.1 or more gives at least P2) and the rationale says why. Owner override: migration 0007 `finding_overrides` (append-only), `PUT /v1/projects/{project_id}/findings/{finding_id}/override` with Idempotency-Key and a required reason, applies from the next scan, audited. Cross-run states on each finding (`new`, `persisting`, `reopened`) and a `comparison` block in the report with `not_observed` (recorded) and `not_comparable` (with a reason, not recorded). OpenAPI contract, authorization matrix and generated types updated.
- Licences and attribution for the signal data: `configs/licence-policy.json` now lists CISA KEV (CC0) and FIRST EPSS. The EPSS terms are not stated as a licence on first.org, and that gap is recorded as a known gap. The report limitations carry the EPSS attribution FIRST asks for. ADR-030 is accepted.

## Unreleased: R1.1 decisions, restore window and shared rate limiter (owner 1)
- Privacy (ADR-019), deletion decided on 2026-12-02: a deleted project can be restored for 48 hours, then its code, stored objects and reports are deleted permanently. `project_purge_grace_seconds` is now 172,800 (limits version `2026-12-02.starting-4`). New `POST /v1/projects/{project_id}/restore` (owner only, Idempotency-Key, matrix row): `200` with the project inside the window, `410 restore_window_closed` after it, `404` for anything else including a purged project. Jobs and runs the delete cancelled stay cancelled. New error class `Gone`, audit event `project.restore`. OpenAPI contract and the generated TypeScript types (`apps/web/src/generated/schema.d.ts`, generated file only) regenerated.
- Framework scope (ADR-017) decided: Express only for R1. Coverage records now mark any other detected server framework `unsupported` (`framework:<name>`) and the run is partial.
- Hosting and cost (ADR-018) deferred until the project is complete; questions kept open.
- psycopg LGPL-3.0 (ADR-012) accepted: unmodified separate library, run as a service and not distributed; re-review before any distribution. `configs/licence-policy.json` exception closed.
- Rate limiter (ADR-016): counters moved from process memory to PostgreSQL (`rate_limit_buckets`, UNLOGGED, migration 0006). One atomic statement per check, own transaction, database clock, fails closed with `503 rate_limit_unavailable`. The in-process `RateLimiter` remains as the test reference.

## Unreleased: R1.2 deterministic source pipeline (owner 3)
- Code index (TRX-24, ADR-023): zero-dependency JS/TS lexer, file inventory with parse state and reason, symbols with spans, imports, Express routes and middleware, handler and mount edges, unresolved edges with reasons, parser errors recorded; persisted per snapshot and summarised in the report. New limit `code_index_max_file_bytes`.

- Merge with `main` (C2/C6 on `main`): rules built into a tool now belong to the pack that tool runs, so the pack manifest and the capability name the same pack and the manifest lists those rule ids too; coverage takes the scan plan, keeps `not_applicable` for a check with nothing applicable and `skipped` (a database-valid state) for a documented skip such as no lockfile or for eligible files the analyser did not read; the publication loop keeps main's observation clustering and adds the plan's eligibility filter.
## Unreleased: R1.2 parity suite and secret findings decision (owner 3)
- C7, deterministic parity: `backend/tests/test_fixture_suite.py` runs the positive and the clean fixture of every registered capability through the real pipeline (ZIP, sandboxed Semgrep, evidence, findings, coverage, report) and runs each case twice in two separate databases, comparing the report with only the per-run ids removed. A missing Semgrep or bubblewrap fails the suite under `CI=true` or `TRACEX_REQUIRE_SEMGREP=1` instead of skipping.
- C8, secret findings: recorded as deferred in ADR-025 with the gate that would have to pass first.

## Unreleased: R1.2 findings, coverage and risk (owner 3)
- C5 (part): stable finding identity v2 (ADR-024), a fingerprint from weakness, file, enclosing code unit and an ordinal, so lines and rule ids can move without changing identity; overlapping observations of one weakness in one file merge into one candidate with all their evidence, distinct root causes stay separate. Rule-based risk policy `risk-policy-1` (severity from the weakness record, priority per Blueprint 05). Coverage moved to `modules/reviews/coverage.py`; a capability with no eligible file is `not_applicable` and no longer makes a run partial. Report findings carry fingerprint, severity, priority, confidence and merged observation count.

## Unreleased: R1.1 A6 status, report and export contracts (owner 1)
- A6 (ADR-029): one public run state (`queued`, `running`, `completed`, `partial`, `failed`, `cancelled`) used by get scan, list, status, findings `scan_state`, report and export. Three stages (`ingest`, `static_analysis`, `report`) are visible as `queued` from scan creation and move through `running`, `completed`, `skipped`, `failed`, `cancelled`; a failure carries an allowlisted reason code and message, later stages are skipped with `upstream_failed`, and a cancel cancels every open stage. Status now has a response model with `failure`, `coverage` and `report_available`.
- Report `report-1` (stored schema_version 1) carries status, scopes, coverage, findings with evidence entries, `needs_review` and `suggested_resolution`. `GET .../export` returns `tracex-export-2`: the stored report as it is plus its digest, built without reading any live table. Report and export verify the stored digest and answer a safe 500 `report_integrity` on a mismatch. 409 codes `report_not_ready` and `no_report`.
- Fix: coverage state `not_executed` violated the coverage_records constraint; it is now `skipped`.
- Tests: `backend/tests/test_status_contract.py` (13), existing tests that seeded reports now use a real digest (`tests/helpers.py seed_report`).

## Unreleased: R1.1 (owner 1)
- A1, cursor pagination (ADR-022): every list endpoint (projects, assets, artifacts, scans, findings, evidence, model connections) takes `limit` and `cursor` and returns `items` and `next_cursor`. `limit` and `offset` paging is gone. New `GET /v1/projects/{id}/scans/{id}/evidence` list. OpenAPI contract and generated TypeScript types regenerated; the web client's `ProjectList` type follows.
- R1.1 A3 project purge job (ADR-027): `modules/projects/purge.py` removes a deleted project's stored objects first and then
  its rows children-first in one transaction, writes a `project.purge` audit entry, and deletes the project row. One pass per
  invocation: `python -m tracex.worker.purge`. Deleting a project now also cancels its queued and leased jobs and its
  non-terminal runs in the same transaction. Immutable tables accept a delete only inside a transaction that sets
  `tracex.purge_project` to that project's id, and audit/security events keep their rows with the project reference cleared.
  The project's Idempotency-Key records go with it, because they name the project with `ON DELETE RESTRICT`.
  Test: rows and objects gone, the old report answering 404, the audit entry present, a second pass idempotent, an active
  project and a second project untouched.
- R1.1 A4 upload finalize hardening (ADR-028): the digest and size are recomputed from the stored object version instead of
  trusted from the intent (a substituted or missing object is rejected), every rejection closes the intent with an
  `upload.reject` audit row naming the reason code, an intent from another project or account answers 404 at both the content
  PUT and finalize, and identical bytes are stored once per project and reused (`reused` in the finalize response and in the
  artifact version's provenance). The approved ZIP limits (50 MiB compressed, 250 MiB expanded, 10,000 entries) are asserted
  as the config values, with one negative test per rejection code.
- Migration 0005: audit/security event project references become ON DELETE SET NULL, the immutability trigger gains the
  purge-only exception, `artifact_versions` is unique per artifact instead of per project, and `upload_intents` gains
  `reuse_object_key` / `reuse_object_version`.
- Limits: `project_purge_grace_seconds` (24 h) added and enforced; `configs/limits.json` version `2026-12-02.starting-3` (ADR-016).
- Docs: ADR-027, ADR-028, roadmap R1.1 marked in progress with the evidence from this branch, known gaps updated.

## Unreleased: engineering foundation
- R1.2 dependency scan: offline OSV-Scanner 2.7.1 (verified offline mode), pinned 10-record npm advisory snapshot, npm lockfile v1/v2/v3 inventory, dependency task skipped with a stated reason when there is no lockfile, per-tool normalizer map, second tool (internal reviewed checks, TOOL-003), WK-002 and WK-003, isolation negative tests for the new bind. See `docs/foundation/dependency-scan.md`. Fixes coverage state `not_executed`, which the database rejects.
- Idempotency-Key on every side-effect mutation (ADR-026, docs/foundation/idempotency.md): project create, rename and delete; upload intent, content PUT and finalize; scan create and cancel; model connection create, rotate and delete. One `idempotency_records` table (migration 0004) stores a keyed payload digest and the first response; a retry with the same key and payload replays it with `Idempotency-Replayed: true`, a retry with a different payload is a 409, a failed attempt leaves the key unused, and concurrent retries serialise on an advisory lock. Scan creation moves onto the shared mechanism (its replay is now 202 with the same body instead of 200 with `replayed: true`). New `POST /v1/model-connections/{id}/rotate` because A2 names rotation and no route existed. The web client sends a fresh key per mutation. 20 new tests; OpenAPI contract and generated types regenerated.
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
- Authorization matrix (R1.1 task A5): a policy table covering every route (`tracex/security/authz_matrix.py`), the generated `docs/security/authorization-matrix.md`, and 210 tests that hold each route to it: 401 with no, expired or revoked session, 404 for another account's object with the same body a nonexistent one gets, 403 for a mutation without the Origin header or the CSRF token, and identical answers when a read is repeated or the page is reloaded. The rate limiter stays in process, with the reasoning and the trigger for moving it written down.

## Semgrep flake investigation (1 Dec 2026)
- Reproduced the exact signature (exit code 2, empty stderr, about 2 s, no signal) deterministically by lowering the address-space ceiling: Semgrep 1.187.0 fails at 2.4 GB and passes at 2.6 GB. Without `--quiet` the hidden message is "semgrep-core exited with 1!". Other limits fail differently and visibly (process limit: bwrap namespace error; CPU limit: exit 152; wall clock: timeout), so they are ruled out as the cause of that signature.
- Not proven: why a 4 GiB ceiling was crossed intermittently on the CI runner. The measured floor on the authoring host is about 2.6 GB, which leaves headroom, so CI's footprint must vary (candidate: more CPU cores on the runner). That was not measured on a runner.
- Fix: ceiling raised to 8 GiB (about 3 times the floor, ADR-016); `--quiet` removed so the tool explains its own failure; runner and dispatcher now record signal, peak RSS, elapsed time and the memory limit with every failure; two tests (headroom over the measured floor, and starvation is reported with the tool's own message).
- R1.2 rule packs (C2): `rules/configuration/` now holds four Express rules (WK-001, WK-014 HttpOnly false CWE-1004, WK-015 unconditional errorhandler CWE-215, WK-016 `cors` origin: true with credentials CWE-942), each with a weakness record, a capability pinned to the Semgrep version, a TypeScript and a JavaScript positive fixture and a clean fixture. Rule packs have a `manifest.json` (file digests, rule ids; `python scripts/rules_manifest.py` regenerates it). The registry rejects digest mismatches, unlisted or missing rule files, duplicate ids, wrong tool-version pins, missing fixtures and one-way references, and computes a capability digest that includes the tool version (stored as the tool run's config digest). All four checks are `experimental`. ADR-017 is still undecided: the packs assume Express only.
- R1.2 applicability and exclusions (C6): checks are applicable only when the package they cover is declared in a `package.json` or imported; otherwise the coverage record is `not_applicable` with the reason. `node_modules` and minified bundles are excluded with a reason, listed in the report (`exclusions`, `not_applicable`). The old `not_executed` coverage state, which the schema does not allow, is now `failed`.
- R1.2 ignored-settings fix (C6): the first version of the new test failed against the spike. A `.semgrepignore` inside the uploaded repository hid every file (zero files scanned, a clean-looking result) and a `nosemgrep` comment suppressed findings. Semgrep is now given each target file explicitly (the runner validates the list) and `--disable-nosem`; `.gitignore`, `.semgrep.yml`, `.semgrep/` and nested ignore files are covered by the same test.
