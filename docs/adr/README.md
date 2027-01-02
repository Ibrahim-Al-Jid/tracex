# Architecture decision records

ADR-001 to 009 come from the design Blueprint. ADR-010 onward record decisions made while building the foundation.

The web application moved to `frontend/` on 7 December 2026. The ADRs that name the old location keep it, because they record what was true when they were written; this line is the index's note of the move.

<!-- docs-paths: historical -->
**Vacant numbers: 006, 018, 020, 039 and 054.** All five were written and then deleted; none of them was skipped. `006-independent-evaluation-repository.md` and `020-benchmark-dataset-and-licences.md` came in with stage zero (`6c64f7c`), `039-r1-4-corpus-feasibility-decision.md` in `de467c5`, and the phase restructure removed all three on 5 December 2026 (`e32bdff2`) together with the evaluation and release work they governed: an independent evaluation repository, the benchmark dataset and its licences, and the R1.4 corpus feasibility decision. `018-hosting-and-cost.md` was deleted on 19 December 2026, with the hosting work it described. `054` was deleted on 26 December 2026, with the Phase 4 panel it governed, which the owner removed from the open work.

The numbers stay vacant rather than being reused, so a reference to ADR-020 in an old commit still means what it meant, and nothing is renumbered to close a gap. Nothing in the tree cites them now; the restructure and this note are the record of why they are gone, and the next decision takes 058, since 057 is the highest written.

- [001 Modular monolith with isolated workers](001-modular-monolith.md)
- [002 React SPA + Vite, FastAPI same-origin API](002-react-spa--vite.md)
- [003 PostgreSQL durable jobs and scoped relational memory](003-postgresql-durable-jobs-and-scoped-relat.md)
- [004 Private versioned S3-compatible artifacts](004-private-versioned-s3-compatible-artifact.md)
- [005 Deterministic orchestration and policy enforcement](005-deterministic-orchestration-and-policy-e.md)
- [007 Separate static and dynamic runtimes](007-separate-static-and-dynamic-runtimes.md)
- [008 Backend-owned OIDC session (superseded by 015)](008-backend-owned-oidc-session.md)
- [009 Feature-based modules](009-feature-based-modules.md)
- [010 Provisional limits (superseded by 016)](010-provisional-limits.md)
- [011 Schema changes only through migrations](011-schema-only-through-migrations.md)
- [012 Pinned dependencies and licence policy (psycopg LGPL-3.0 accepted 2026-12-02)](012-pinned-dependencies-and-licence-policy.md)
- [013 OpenAPI contract and generated types](013-openapi-contract-and-generated-types.md)
- [014 Align the API shape and the web stack with the Blueprint](014-blueprint-alignment-api-and-web.md)
- [015 Email and password authentication (deviation from the Blueprint)](015-email-password-authentication.md)
- [016 Starting numeric limits (and the rate limiter decision, 2026-12-02)](016-numeric-limits.md)
- [017 Framework scope (accepted 2026-12-02: Express only for Phase 1)](017-framework-scope.md)
- [019 Privacy requirements (partly decided: 48-hour retention of a deleted project, decided 2026-12-02 and confirmed 2026-12-04, then permanent deletion)](019-privacy-requirements.md)
- [021 Password reset delivery over SMTP](021-password-reset-delivery.md)
- [022 Cursor pagination on every list endpoint](022-cursor-pagination.md)
- [023 Code index built on a small lexer, not a full parser](023-code-index-lexer.md)
- [024 Stable finding identity and rule-based risk policy](024-finding-identity-and-risk-policy.md)
- [025 Secret findings (deferral lifted by 041: gitleaks and the secret checks ship)](025-secret-findings-deferred.md)
- [026 Idempotency-Key on every side-effect mutation](026-idempotency-keys.md)
- [027 Project purge, and the audit trail outliving the project](027-project-purge.md)
- [028 Digest pinning and reuse of stored bytes at upload finalize](028-upload-digest-pinning-and-byte-reuse.md)
- [029 Status, report and export contracts](029-status-report-and-export-contracts.md)
- [030 Exploit signals, owner override and cross-run finding states](030-exploit-signals-override-and-finding-states.md)
- [031 Specialist profiles, the Analysis Lead as code, the validation policy and the conditional reviewer](031-specialists-lead-validation-reviewer.md)
- [032 Persisted review activity, checkpoints and partial recovery](032-persisted-activity-and-partial-recovery.md)
- [033 Redaction and model request scope](033-redaction-and-model-request-scope.md)
- [034 A scheduled maintenance pass, and the retention it enforces](034-scheduled-maintenance-pass.md)
- [035 A statement bound on every connection, and what a cancelled statement answers](035-statement-and-idle-transaction-bounds.md)
- [036 Exposure escalation from a declaration the asset owner makes](036-exposure-escalation-from-a-declaration.md)
- [037 Which model connection a scan runs with (named per scan), and the review seam](037-model-connection-selection-and-the-review-seam.md)
- [038 Tool-result cache (proposed 2026-12-04, Phase 1.6; default off)](038-tool-result-cache.md)
- [040 A rootless Podman backend for the analyzer runner](040-rootless-podman-analyzer-backend.md)
- [041 Secrets scanning ships in the worker image](041-secrets-scanning-in-the-worker-image.md)
- [042 A check ships its own config, and the run says which one it used](042-a-check-ships-its-own-config.md)
- [043 A finding's code block is stored in the report body](043-a-finding-code-block-is-stored-in-the-report-body.md)
- [044 A report served is the stored report minus the blocks it cannot prove](044-a-report-served-is-the-stored-report-minus-unprovable-blocks.md)
- [045 A review of the same bytes gets its own snapshot](045-a-review-of-the-same-bytes-gets-its-own-snapshot.md)
- [046 An installation is connected by the person who owns it](046-an-installation-is-connected-by-the-person-who-owns-it.md)
- [047 A catalogue model may be called without a pinned upstream](047-a-catalogue-model-may-be-called-without-a-pinned-upstream.md)
- [048 The model list comes from the provider, not from the registry](048-the-model-list-comes-from-the-provider.md)
- [049 An account is named by a username, and it signs in with either](049-an-account-is-named-by-a-username-and-signs-in-with-either.md)
- [050 The report body stays a versioned document, not a contract component, for R1](050-the-report-body-stays-a-versioned-document-for-r1.md)
- [051 A finding can be dispositioned by the person who owns the project](051-a-finding-can-be-dispositioned.md)
- [052 The owner can read the raw output a tool produced](052-the-owner-can-read-a-tool-s-raw-output.md)
- [053 The four-phase model is the roadmap](053-the-four-phase-model.md)
- [055 The write grant is recorded per installation and per repository, and checked before each action](055-the-write-grant-is-per-repository-and-checked-before-each-action.md)
- [056 An imported observation is its own table, `imported_observations`](056-an-imported-observation-is-its-own-table.md)
- [057 A refused link is an error with its reason, not a coverage record](057-a-refused-link-is-an-error-not-a-coverage-record.md)

## The retired numbering, and where it is mapped

[ADR-053](053-the-four-phase-model.md) retired the earlier plan's phases, and its numbers still appear in prose: "R1
phase 1.2", "step 1.7". They name a batch of work in a plan that no longer exists, not a phase of the four-phase model.
The phase an item belongs to is the phase whose table carries it in
[07-delivery](../blueprint/07-delivery.md), and this is the only place the old numbers are mapped:

| Retired number | Page | What it named |
|---|---|---|
| R1 phase 1.2 | [foundation/dependency-scan.md](../foundation/dependency-scan.md) | the OSV-Scanner path and the second tool |
| R1 phase 1.3 | [foundation/model-gateway.md](../foundation/model-gateway.md) | the model gateway: adapters, secrets, verification, budget |
| R1 phase 1.5 | [foundation/github-intake.md](../foundation/github-intake.md) | the read-only GitHub App intake |
| R1 phase 1.6 | [foundation/parallel-analysis.md](../foundation/parallel-analysis.md) | bounded parallel static analysis |
| step 1.7 | [foundation/measuring-jobs.md](../foundation/measuring-jobs.md) | how a job is measured, and the numbers a run leaves |

A page that carries one of these numbers in its title is not claiming a phase. A page that uses one to place work in the
roadmap is wrong, and the correction is the item row in 07-delivery.
