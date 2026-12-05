# R1 release manifest and sign-off pack (task A8, skeleton)

**Status: R1 is closed as a stage and was not released. The model test of the pilot was deferred by Ibrahim Hamdy on 5 Dec 2026.** It was closed on 5 Dec 2026 with its gaps written down in section 0. No gate passed, no release version string exists and no tag was created. This file has the structure the Blueprint requires (`TraceX_Blueprint/08-delivery.md`, "Release gate and risk register") and holds only values that `main` proves. Each value names the file or command it came from. The sections after 0 are kept as the record of what a release would still require, and every remaining item is carried by R2 (`docs/roadmap.md`). Do not replace a placeholder with an estimate: fill it from the real run, or leave it.

Re-measured against `main` at `637b6d761d80406121815116c6f8f25cc7343931` on 5 Dec 2026 (fourth refresh; the earlier ones were measured at `4748ac3`, `96c71e1` and `9d32d5e`). Owner: owner 1 (A8). Not a release claim. This refresh was prepared on its own branch, and no other pull request was open. The earlier draft was measured at `c9fb1a2` and named #101 and #102 as open; both have since merged, and this draft replaces its measurements.

Commit SHAs cited below from before 4 Dec 2026 refer to the pre-rewrite history: `main` was rewritten on 4 Dec 2026, so the same content now carries different SHAs. Read a cited SHA as the tree it names; a CI run id resolves the run.

How to read the markers:

- **PROVEN (main)**: read from a file in the repository at the commit above, or produced by a script run at that commit.
- **PLACEHOLDER (R1.7)**: only the R1.7 pilot or release gate can supply it.
- **PLACEHOLDER (owner)**: a named role has to supply it.

## 0. Closure record (5 December 2026)

R1 was closed as a stage, not released. The Blueprint's exit gate for R1 (`TraceX_Blueprint/08-delivery.md`, "end-to-end source pilot, seven arms, isolation and parity") was not met: the seven-arm pilot did not run, no benchmark result exists and none of the four required sign-offs was given. The gate was changed on 5 Dec 2026 by Ibrahim Hamdy to HM on 10 declared holdout cases and R on all 24, 1 repeat, point estimate only (`TraceX_Blueprint/08-delivery.md`, "Gate change: the R1 pilot"); the seven-arm design moved to a later stage with its own gate. A release claim here would be a false record, so there is none: no version string, no release commit, no tag.

### What ran for real

- One scan with source shown to a model: the API and worker with account code sharing on, the repository's own `positive` fixture, the free Nemotron model on OpenRouter through the development-only no-ZDR path. State `partial`, 2 calls, 5,088 tokens, one model note on the one rule finding, no model-originated finding (`docs/foundation/live-runs/2026-12-05-first-scan-with-source-shown-nemotron.md`).
- GitHub App intake against real GitHub: installation token exchange, repository list, an intake at a pinned commit that matches GitHub's HEAD, and the two 422 refusals (`docs/foundation/github-live-check.md`).
- A rules-only baseline over the 64 development cases: 50 measured and 14 unmeasured, because the sandbox could not start on a box whose user already carried 244 unreaped zombie tasks, which is environmental and not a rule defect. Failure-inclusive recall on the measured cases, with the denominator shown: WK-001 8/9, WK-014 2/2, WK-015 9/13, WK-016 9/10; precision 1.0 on all four, so 0 false positives. These are development cases with visible labels: a trial baseline, not a gate, and the holdout was not run for this closure, and per `docs/foundation/pilot-design.md` section 14 the split v1 holdout is already spent for WK-015 and WK-016, so those two cannot be scored on it (`evaluation/reports/pilot-trial-rules-development-2026-12-05.json`).
- A defect the trial found, fixed before closure: a route with two or more unresolved handlers on one line produced two identical `handled_by` edges, the insert hit `pk_code_edges` and the whole scan failed with no report. It blocked 10 of 64 development cases when counted on current `main`; on the older base those cases failed earlier, at sandbox start, which is why it only became visible once the process-cap fix landed. Identical edges are now stored once and every edge id is unchanged (`backend/tests/test_code_index_duplicate_edges.py`).

### The R1 pilot at close (5 December 2026)

Recorded exactly as it happened, with no benchmark number, no accuracy figure and no inference from any case.

- Frozen configuration `bafb76c0adb0a1da29d689941e233b35ff4a35007ebf40065106500ef9cfb76e` (`evaluation/reports/holdout-config-r1-pilot.json`, merged in `15d96d0`), experiment `r1-pilot-hm10-vs-r24-v1`. The HM subset was fixed and committed before any holdout case ran (`evaluation/reports/hm-subset-v1.json`).
- **R (rules only), all 24 holdout cases: ran.** All 24 ended `status ok`, state `completed`, with zero model requests. No score was computed from them and none is reported. Rows: `evaluation/reports/r1-holdout-r-rows.jsonl`.
- **HM (hybrid), 10 declared cases: three attempted, none measured.** Rows: `evaluation/reports/r1-holdout-hm-partial-rows.jsonl`.
  - `Lulu54368__WebIT`: unmeasured, 9 model calls, 23,798 tokens; AGT-003 reviewed none of its 150 candidates (`invalid_model_output`, `budget_exhausted`).
  - `ging__fiware-pep-proxy`: unmeasured, 4 model calls, 21,321 tokens; AGT-001 did not finish (`model_unavailable`), AGT-002 did not finish (`invalid_model_output`), AGT-003 reviewed 1 of its 118 candidates (`budget_exhausted`).
  - `giscafer__Vue-order`: unmeasured, 0 model calls, 0 tokens. Nothing else is stated about it.
  - The other 7 HM cases were not run.
- One-line model finding: three HM cases were attempted and none was measured; the first returned invalid model output across 9 calls and then hit the daily cap, the second returned model unavailable and invalid output across 4 calls and hit the cap, and the third never ran a model call.
- Invalid model output as its own line: it appears in 2 of the 3 attempted cases (the first and the second). That is a count from three cases, not a rate, and no rate is drawn from it.
- Model requests: 13 recorded calls in the three rows (9, 4 and 0), measured. Two earlier attempts were stopped by pytest's 120 s timeout and wrote no rows (one by a `timeout 100` run of one case, one a background run); their requests are **an estimate, not a measurement**, and are not in the 13. Earlier live checks on the same free keys (the first scan with source shown, 2 calls; a SEC-004 check, 2 calls) are recorded in their own live-run notes.
- **Development-only no-ZDR endpoint.** Every HM run used the free Nemotron model on OpenRouter through the development-only path that does not guarantee zero data retention (`TRACEX_E2E_ALLOW_NO_ZDR=1`). That deployment decision (`docs/roadmap.md` R2 item 6) does **not** cover these runs. The HM arm sent public holdout source code to that endpoint; no private code was sent.
- The holdout access was recorded in `evaluation/reports/holdout-access-log.jsonl` (configuration digest above, result digest of the two row files `64f5e6e8a5e12559cb9a2a1ee0b5d5f8f22e99c1688580296ab9983d19cb084e`). The run did not complete, so the holdout counts as accessed for this configuration. WK-015 and WK-016 were already spent on split v1.
- **Why the pilot stopped.** Ibrahim Hamdy deferred the model test and the pilot on 5 Dec 2026. It may be tried later, not now. No benchmark was run and no gate was evaluated.

القرار: معتمد — إبراهيم حمدي، 5 ديسمبر 2026

### What ran partially or is unmeasured

- AGT-002 and AGT-003 behaviour: in the one real scan AGT-002 had no lockfile and AGT-003's model answer was invalid, so both were partial by design, and neither specialist's quality has been measured.
- The free-tier hybrid trial stopped at the provider's daily cap: every call answered 429 `free-models-per-day`, so that case is `unmeasured` (`docs/foundation/live-runs/2026-12-05-pilot-trial-free-tier-cap.md`).
- One rules-mode case with no report, separate from the 14 the sandbox could not start.
- The product-level count after the dedupe fix: 61 of the 64 development repositories can be scanned and 3 cannot until the errors policy in R2 is decided. That figure comes from a 14-case rerun plus the 50 earlier measured cases, not from one clean 64-case run on a single build.

### What was never run

The R1 pilot gate (R was run on the 24 holdout cases without scoring, HM was attempted on 3 of 10 and measured none, see the pilot record above, and no threshold was evaluated); the seven-arm pilot with ablations, repeated runs and failure-inclusive scoring; the shipped zero-data-retention policy (a deployment decision, see `docs/roadmap.md` R2 item 6); a backup and restore drill on a host; (a private repository, a suspended installation and the provider rate limit path were run on 5 Dec 2026, see the live-run note, and are no longer on this list); isolation verification on a dedicated analyzer host.

### Where the remainder lives

Every open item moved to R2 as an explicit item with its blocker. `docs/roadmap.md` carries the ordered list: the tool-`errors` policy first, because it decides what counts as a fatal tool failure, then the per-user process cap, the all-or-nothing scan outcome, the pilot numbers, the four sign-offs, and ZDR plus a paid model.

**The tool-`errors` policy.** Any entry in a static tool's errors list fails the entire scan: the run ends failed, no report is produced and no partial result is kept, even when the tool exited normally and returned valid findings. In the 64 development cases this blocked three repositories: `antrannguyen__E-Commerce-project` (Semgrep reported one warn-level PartialParsing note, a syntax error in `server.ts` line 16), `materiahq__materia-server` (two warn-level Timeout notes for rules running on the minified vendored file `docs/swagger-ui-bundle.js`) and `sahat__hackathon-starter` (the dependency lookup reported no offline OSV database for the GIT ecosystem; the likely trigger is a git-sourced dependency, not confirmed). Each is a coverage gap the report could list as a limitation, but deciding which tool errors are fatal is a policy decision, deliberately not changed at closure because a rushed change could turn real failures into silent successes. It includes one log defect: the `ToolFailure` raised for this case carries no tool id, so the log says `tool=` blank. Evidence: a rerun of the 14 earlier-failed cases on `main` `a12d76d` plus a direct Semgrep run on the same uploaded trees, with no code changed for it.

## 1. Version and commit

| Field | Value | Source |
|---|---|---|
| Release label | R1 / v0.1 "Hybrid Security MVP" (planned label, not yet released) | `docs/roadmap.md` (R1 heading), `TraceX_Blueprint/08-delivery.md` (release table) |
| Release version string | `0.1.0`, aligned in the three places on 5 Dec 2026 (`backend/pyproject.toml`, `backend/src/tracex/__init__.py`, the API title). No git tag exists. Before that, `pyproject.toml` and `__init__` said `0.0.0` and the API title said `0.1.0`. | files named |
| Commit measured for this draft | `637b6d761d80406121815116c6f8f25cc7343931` (`Bump the github-actions group across 1 directory with 5 updates`) | `git log` on `main` |
| Release commit | The commit that carries this record. A commit cannot name its own SHA, so read it from `git log` (the commit that adds this text). It changes only documents and evidence files compared with `15d96d0fa33a9e206bdd6647880133e346098020`, the commit the pilot ran on and the Platform row is signed against. No gate passed. | `git log` |
| Stage status at this commit | Stage 0 Done. R1.1 to R1.6 In progress. R1.7 In progress: the bounded parallel static analysis merged and B7, its frontend regression pass, is complete for the Chromium scope, while its seven-arm pilot, security regression pass, release gate and every hosting-dependent item have not started. | `docs/roadmap.md` ("Rules", "All stages at a glance"; the two agree again as of this draft) |

## 2. Capability digest

Digests are the SHA-256 values `capability_digest()` and `pack_digest()` return in `backend/src/tracex/intelligence/tools/registry.py`, recomputed at `9d32d5e` from `load_registry()` + `require_valid()`; they change again with any later capability, tool definition, rule or weakness edit. A digest covers the capability record, its tool and exact tool version, its rule pack digest and the weakness definition version, so any change to one of them changes it.

| Capability (file in `capabilities/`) | Weakness | Capability version | Support state | Capability digest |
|---|---|---|---|---|
| `CAP-WK-001-express-session` | WK-001 | 1 | experimental | `d8d4bfa12fe5b0a36b59fc5e2bc884c2c6a3a8d0bcc8e40f9b0cc1761cb6ad4e` |
| `CAP-WK-002-npm-lockfile` | WK-002 | 1 | experimental | `92aaef30cfd2fcb5de88b071d79e6a19ddb21e3cae2b1cfc8d5c777d17f4a6bb` |
| `CAP-WK-003-npm-lifecycle-script` | WK-003 | 2 | experimental | `08cd929969f83584c2c528577f81d4c080f72eb3030978ba1e199783a0d0c4ea` |
| `CAP-WK-003-npm-unpinned-range` | WK-003 | 2 | experimental | `2772748572dd2343805c7edd47db7042f4b1e73d169c1f8b2b5b9b1156cfb25a` |
| `CAP-WK-014-express-session-httponly` | WK-014 | 1 | experimental | `18acb8f834b0586d63ee27a7336302ed035d02a721a07417626a59fa7944ae4a` |
| `CAP-WK-015-errorhandler-unconditional` | WK-015 | 1 | experimental | `782838ed9bf4e5ddc1278b67b978e7b0b7b7907e1459f825ca4875efcd5c6f09` |
| `CAP-WK-016-cors-any-origin-credentials` | WK-016 | 1 | experimental | `5d0f8e34a94afb2382841778f7ff6c7668456db5d076358ede4a8daa0333b9d2` |
| `CAP-WK-017-npm-non-registry-dependency` | WK-017 | 1 | experimental | `76710b0974e2e060d149a119d68c1bafafb0605dce6b903ccb08bda8945c33a6` |
| `CAP-WK-018-npm-insecure-lockfile-source` | WK-018 | 1 | experimental | `de945f2fd4243bc3f57b9fc9f9d1323f6d1df361b9f8db8de649aaa47aa47064` |
| `CAP-WK-019-npm-insecure-npmrc` | WK-019 | 1 | experimental | `8d251b8476f80a72ba693bded782ae9ca584de8308306022f476b9c9632278d1` |

| Rule pack (`rules/<pack>/manifest.json`) | Version | Tool | Pack digest |
|---|---|---|---|
| `configuration` | 1 | semgrep | `ae31b5a8c3b2fea6d3679f9ff398fc1550b97401608e251e49750e6c597aea5c` |
| `dependency` | 1 | osv-scanner | `1e654ff5f189e7d7db183c3914e2fbbad49bc24fee1b90e4404d5771b94defdf` |
| `internal-checks` | 1 | internal-checks | `e0a0f6a8b1252f9bd279c16f5e3cc494f34a29559886b0838390f201ff18e626` |

- Supported capability set today: all ten capabilities are `experimental`. None is `supported`. Source: the `support_state` field in each `capabilities/*.json`; `docs/roadmap.md` (C2) says the same.
- Scope limits that bound the claim: Express only for R1 (ADR-017, `docs/adr/017-framework-scope.md`); JavaScript and TypeScript only (`languages` in the capability files).
- These digests are for `637b6d7`, recomputed there from `load_registry()` + `require_valid()` (which returns no errors), and all ten capability digests and all three pack digests are identical to the `9d32d5e` refresh: no capability, tool definition, rule or weakness file moved between the two commits. Five values differ from the refresh before that (`96c71e1`): `CAP-WK-001`, `CAP-WK-014`, `CAP-WK-015`, `CAP-WK-016` and the `configuration` pack digest, because the four Express configuration rules were widened (variable options, a namespace import) and their capability records and the pack manifest changed. The other nine digests are the same, because no capability, tool definition, rule or weakness file behind them changed. The capability versions are still 1, and the support states are still `experimental`. They change if R1.3 to R1.7 touch one of those files. **PLACEHOLDER (R1.7)**: recompute at the release commit, and list any capability promoted from `experimental` with the evidence that justified it.
- To reproduce (needs the backend dependencies installed): from `backend/src`, load with `load_registry()`, check with `require_valid()`, and print `capability_digest(reg, id)` and `pack_digest(reg, pack)`.

## 3. Tool, model and rule versions

Tools (pins from `.github/workflows/ci.yml`, definitions in `tool-definitions/`, licences in `configs/licence-policy.json`; `python scripts/version_manifest.py` exits 0 at `9d32d5e`, which checks that these agree):

| Tool | Version | Licence (policy file) | Pin source |
|---|---|---|---|
| Semgrep Community Edition | 1.187.0 | LGPL-2.1 engine; only TraceX-authored rules used | `pip install semgrep==1.187.0` in `ci.yml`; `tool-definitions/semgrep.json` |
| OSV-Scanner | 2.7.1 (offline mode) | Apache-2.0 | release URL and SHA-256 check in `ci.yml`; `tool-definitions/osv-scanner.json` |
| Internal reviewed checks (TOOL-003) | 2 | TraceX-authored | `tool-definitions/internal-checks.json` |

Rules and knowledge:

| Item | Version | Source |
|---|---|---|
| Rule packs | `configuration` 1, `dependency` 1, `internal-checks` 1 | `rules/*/manifest.json`; `python scripts/rules_manifest.py --check` exits 0 |
| Weakness records | WK-001 `foundation-spike-1`, WK-002 `osv-snapshot-npm`, WK-003 `internal-checks-1`, WK-014, WK-015, WK-016 `r1.2-1`, WK-017, WK-018, WK-019 `internal-checks-2` | `source_version` in `knowledge/weaknesses/*.json` |
| Offline advisory snapshot | `npm-2026-12-04`, every reviewed npm advisory in the OSV export: 7,844 GHSA records covering 3,778 packages (malware and unreviewed records are excluded, and the export is one moment), zip SHA-256 `6ef69ba76e5565bdf4b416ad99b4dfbbf0c379426cfaa58f427cfe0020cd341f` | `knowledge/advisories/osv-snapshot/SNAPSHOT.json`; `python scripts/advisory_snapshot.py` exits 0 |
| Risk policy | `risk-policy-3` (ADR-036) | `POLICY_VERSION` in `backend/src/tracex/modules/risk/policy.py` |
| Starting limits | `2026-12-04.starting-5`, which added `idempotency_record_ttl_seconds` (7 days, ADR-034) | `configs/limits.json` |
| Run manifest classifier version | `foundation-0` (hard-coded) | `backend/src/tracex/api/routes_scans.py` |
| Report and export schemas | `report-1` (stored schema_version 1), `tracex-export-2` | ADR-029, `CHANGELOG.md` |
| Runtimes | Python 3.12 and Node 22 in CI; the web image's build stage moved to `node:26-slim` in #177 on 5 Dec 2026, and its runtime stage is `nginx:1.31-alpine` | `runtimes` in `docs/foundation/version-manifest.json` (still declares Node 22), `apps/web/Dockerfile`, `.github/workflows/ci.yml` |
| Dependency lock files | 74 Python packages and 278 npm packages. SHA-256: `version-manifest.json` `6e50c5d787fa3eb0b5ba1bd639181de533452e263034a5da9e94b06094e52f82`, `requirements.lock` `4d8b912340f34b181ce2b9ceb02eaf4817cf4afecb6d7bb7845d0f968b8a97b5`, `package-lock.json` `0911a43726d85dd29ef53741081dfe9d91655a45a7b744116da7950dd441e0e7` | files named |

Model (a scan calls a model only when the caller names a ready connection for it, ADR-037):

- Providers: `openai`, `anthropic`, `gemini` and `openrouter`, plus the development-only `fake` provider. Real provider adapters exist for all four (`backend/src/tracex/intelligence/models/providers.py`) and every connection is verified against the provider before use. A scan that names a ready `model_connection_id` pins it and the worker builds the model layer for that run; a scan that names none stays deterministic and says `model_not_configured`. Source code goes to a model only when the account has turned on `share_code_with_models` (`GET` and `PUT /v1/account/code-sharing`, off by default). Source: `docs/foundation/model-gateway.md`, `known-gaps.md`, ADR-037.
- Models: the server catalogue `configs/model-profiles.json` (with a price per million input and output tokens for each, and where each was read) currently names `gpt-5.4-mini` (OpenAI), `claude-haiku-5-5` (Anthropic), `gemini-3.5-flash-lite` (Gemini) and `openai/gpt-5.4-mini` through OpenRouter, with a 2,048-token output cap and a 30-second timeout each. They are configuration, not measured choices.
- Provider and model the pilot actually used: OpenRouter, `nvidia/nemotron-3-ultra-550b-a55b:free`, upstream Nvidia, development-only no-ZDR path, two separate free keys at 50 requests a day each (`evaluation/reports/holdout-config-r1-pilot.json`). No other model was used and nothing was paid.
- Prompt and profile versions (R1.5, `backend/src/tracex/intelligence/agents/profiles/`): `AGT-001` source configuration and `AGT-002` dependency, both specialists, version 1, release R1, prompt hashes `b64ac37b` and `cb6b529e`; `AGT-003` validation reviewer, version 1, prompt hash `a47b40ce`. A run records `id@version+prompt_sha256[:8]` in `agent_runs.profile_version`. These are the profiles as committed, not a measured choice. Source: each `profile.json` and its `prompt.md`; the loader refuses a prompt whose hash does not match.
- Effective configuration digest of the pilot runs: `bafb76c0adb0a1da29d689941e233b35ff4a35007ebf40065106500ef9cfb76e`.
- Container images: `compose.yaml` uses `postgres:16` by tag, and the API and web images are built locally from the Dockerfiles. No image digest is pinned and no registry or image tag exists. Image digests: **not produced**. No image was built for a release and none was pushed.

## 4. Migration head

- Alembic head: **`0021`** (`job_origin_request_id`, which adds the nullable `jobs.request_id`; `0020` `account_code_sharing` was merged in #125 at `a874b3e`). Chain from the files in `backend/migrations/versions/`: `0001` r1_core, `0002` immutability_triggers, `0003` password_auth, `0004` idempotency_records, `0005` project_purge_and_byte_reuse, `0006` rate_limit_buckets, `0007` finding_overrides, `0008` model_connection_verification, `0009` verification_history, `0010` model_not_available_status, `0011` model_usage_charged_tokens, `0012` model_usage_call_fields, `0013` verification_history_immutable, `0014` agent_runs_and_validation_evidence, `0015` review_activity_and_checkpoints, `0016` agent_rows_carry_a_unit, `0017` review_budget_in_shared_storage, `0018` asset_exposure_and_declared_criticality, `0019` review_runs_pin_a_model_connection, `0020` account_code_sharing. Each `down_revision` points to the one before; `0001` has none. `0014` to `0017` landed with R1.5 and the shared review budget after the previous draft.
- Applied by: the `migrate` service in `compose.yaml` (`alembic upgrade head`).
- Tested: `backend/tests/test_migrations.py` has an upgrade from the previous revision with data, a schema/migration drift check, `test_downgrade_to_base_and_back` (empty database only), and the immutability, constraint, foreign-key and cascade tests, including `test_verification_history_is_append_only`. CI runs the backend job (`ci.yml`).
- Head at `15d96d0` and at the release commit: `0021`. No migration was added after the one named above (the latest file in `backend/migrations/versions/` is `0021_job_origin_request_id.py`).
- **PLACEHOLDER (R1.7)**: result of the Blueprint's "migration test on clean and previous schema" and rollback check run on the release build against a database holding real rows. Not run by this draft.

## 5. CI run

| Field | Value | Source |
|---|---|---|
| Last green run on `main` | Run id `47493670583`, event `push`, commit `637b6d761d80406121815116c6f8f25cc7343931` (the head measured above), conclusion `success`, read from the API on 5 Dec 2026 after it finished | GitHub Actions API for `Ibrahim-Al-Jid/tracex`, https://github.com/Ibrahim-Al-Jid/tracex/actions/runs/47493670583 |
| Jobs in that run, all `success` (15 check runs) | `backend` (an aggregate that needs `backend-static` and `backend-tests (1)` to `backend-tests (4)`, all `success`), `web`, `web-e2e`, `web-e2e-real`, `evaluation`, `isolation`, `docker`, `migration-rollback`, and `image-scan` (report-only: it exits 0 on findings, so its `success` says the scan ran or could not run, not that the images are clean; `docs/foundation/image-scan.md`) | same run, jobs list |
| Previous measured run | Run id `47417179997` on `9d32d5e`, the head of the previous refresh, `success` (14 check runs) | https://github.com/Ibrahim-Al-Jid/tracex/actions/runs/47417179997 |
| Release CI run | **PLACEHOLDER (R1.7)**: id, commit and conclusion of the last green run on the release commit | none yet |

What the jobs cover (read from `.github/workflows/ci.yml`; the run's job names match):

- `backend-static` (ruff, mypy on `src`, `export_openapi.py --check`, `version_manifest.py`, `advisory_snapshot.py`, `docker compose config -q`) and `backend-tests (1)` to `(4)` (backend pytest shards against PostgreSQL 16 with the pinned tools installed); `backend` only aggregates them. Before the split, one `backend` job ran: ruff, mypy on `src`, Semgrep 1.187.0 and OSV-Scanner 2.7.1 installed so the real end-to-end tests run, backend pytest against PostgreSQL 16, `export_openapi.py --check`, `version_manifest.py`, `advisory_snapshot.py`, `docker compose config -q`.
- `web`: `npm ci`, lint, typecheck, `check:types` (generated types drift), tests, build.
- `web-e2e`: Playwright with Chromium and the seven journeys in `apps/web`, which answer the API by route interception and therefore exercise no backend.
- `web-e2e-real`: five journeys against a real API, worker and PostgreSQL with the pinned Semgrep and OSV-Scanner (#113).
- `migration-rollback`: applies every migration, downgrades them, and checks the schema comes back, so a migration that cannot be reversed fails here.
- `evaluation`: pytest in `evaluation/`.
- `isolation`: `analyzer-runtime` tests with `TRACEX_REQUIRE_ISOLATION=1` on bubblewrap, then again under rootless Podman, plus one real Semgrep scan through Podman (ADR-040). Podman is verified on that CI runner only.
- `docker`: build both images, include the review worker, run a real scan through the stack, run the HTTP smoke test, bring the stack up, smoke test through the web proxy (health, register, sign in, session), stop, start, sign in again.

Not covered by CI at `637b6d7`: `rules_manifest.py --check` is not a CI step (it was run for this refresh); the rootless OCI backend on any host other than the CI runner, the PowerShell scripts, a dedicated analyzer host, a backup and restore drill, and the seven-arm pilot. Sources: `docs/foundation/known-gaps.md`, `docs/roadmap.md`.

The CI flake is still on record and it recurred on 5 Dec 2026: run `47492026273` on `89fde9e` failed `backend-tests (4)` on `test_same_snapshot_gives_the_same_report[CAP-WK-015-errorhandler-unconditional:positive]`, and run `47492910596` on `836ba7e` failed `backend-tests (3)` on `test_capability_positive_fixture_fires_only_its_rule_and_clean_fixture_is_silent[CAP-WK-014-express-session-httponly]`. Both times a Semgrep run raised `ToolFailure` in the dispatcher (`status=failed`, exit code 2, peak RSS about 20 MB in the first), a different test each time, and the same tree passed every check on the pull-request runs of the same day. Run `47493670583` on `637b6d7` was green, so nothing is left broken on `main`, but a required check can still go red at random. Source: the two run pages, `docs/foundation/known-gaps.md`.

## 6. Benchmark report

**NOT RUN. No R1 benchmark result exists and none is stated here.** The pilot was deferred by Ibrahim Hamdy on 5 Dec 2026 (see section 0, "The R1 pilot at close"). The runs that did happen are recorded there without a score.

| Field | Value |
|---|---|
| Pilot design (R1 gate, changed 5 Dec 2026) | two arms: HM on 10 declared holdout cases and R on all 24, 1 repeat, failure-inclusive scoring, point estimate only with no spread and no superiority claim. HM runs on 10 declared cases and R on all 24; the 10 are fixed by `evaluation/tools/hm_subset.py` (rule v1, hash order inside each label group, quotas WK-001 2, WK-015 2, WK-016 1, no label 5), written and committed before any holdout case ran and listed in `evaluation/reports/hm-subset-v1.json`: 5 positive and 5 negative. Only 2 positives are on weaknesses still blind (WK-001); 3 are WK-015 or WK-016, spent. Five positive cases say very little about recall: any recall figure is weak, and the report must say "10 cases, not 24". The seven-arm pilot with ablations at matched budgets and repeats (`TraceX_Blueprint/07-evaluation.md`, TEST-013) is a later stage with its own gate. Holdout caveat to state with any result: WK-015 and WK-016 are spent on holdout split v1 (`evaluation/datasets/express-config-corpus/holdout-spent.json`), so their rows are reported as not blind; rules were also read against the whole corpus before the split (`docs/foundation/holdout-discipline.md` rule 7) |
| Report file | none. Raw rows only: `evaluation/reports/r1-holdout-r-rows.jsonl` and `evaluation/reports/r1-holdout-hm-partial-rows.jsonl` |
| Experiment id, arms, cohort size, frozen holdout | `r1-pilot-hm10-vs-r24-v1`; R on 24 ran (no score), HM on 10 declared, 3 attempted and none measured; split v1; configuration digest `bafb76c0adb0a1da29d689941e233b35ff4a35007ebf40065106500ef9cfb76e` |
| Product commit, tool, rule, advisory, prompt and model versions used | `15d96d0fa33a9e206bdd6647880133e346098020`; versions in sections 2 and 3 |
| Detection, false positive and cost figures, with uncertainty | none. Not computed and not reported |
| Release threshold and whether it was met | **Not run.** The thresholds are approved and unchanged; nothing was evaluated against them |

What exists on `main` is foundation feasibility data. It is not a quality score and must not be presented as the R1 benchmark:

- `evaluation/reports/ossf-first40-semgrep-1.187.0.json`: dataset `ossf-cve-benchmark@91c59fd54b2b768c0f310bb0027d2ac59cdf74d4`, 40 cases, 39 scanned, 1 source missing, 0 tool errors, 0 cases with a weakness class the rules cover, 0 line hits, 0 file hits.
- `evaluation/reports/ossf-subset-semgrep-1.187.0.json`: same dataset, 14-case committed subset, 14 scanned, 0 tool errors, 0 cases in rule scope, 0 hits.
- Reading: the benchmark has no case for the weakness classes the registered rules cover, so these runs measured nothing about detection. Source: `docs/foundation/known-gaps.md` (Benchmark, Evaluation scope).

## 7. Known limitations

Copied from the repository, not re-assessed. Full lists: `docs/foundation/known-gaps.md`, `docs/roadmap.md`. Update this section from those files at the release commit, since they change.

- Model use is opt-in per scan (ADR-037) and source code is sent only when the account turned on code sharing (off by default). The R1.3 gateway, four provider adapters, key verification, shared review budgets and per-call `model_usage` accounting are built and tested against mocked providers; real-provider tests are kept in `backend/tests/test_model_gateway_live.py` and skip without a supplied key. The team reported one live key verification (`openrouter`, 4 Dec 2026, create 201 then verify `ready`) and one run of that live suite with a key (3 passed, 9 skipped); the repository keeps no evidence of either beyond that report. No scan has sent source code to a model and no hybrid result exists: the 4 Dec 2026 real-model journey ran end to end with real calls and code sharing off. `known-gaps.md`.
- GitHub intake: `POST /v1/projects/{project_id}/github-intakes` reads a granted repository at a pinned commit into a project artifact, with the same bytes and snapshot digest as the same files uploaded as a ZIP (a real scan of each reports the same findings). It is tested offline against a stub and a fake HTTP transport; the App JWT, the installation token and the intake route have never run against GitHub, while an unauthenticated fetch and the normaliser have (`github-live-check.md`). The web app has an intake screen (#133). `docs/foundation/github-intake.md`.
- Ten checks, all `experimental`: the Express checks, the package.json checks and three npm supply-chain checks (a dependency from a git, URL, path or shorthand source; a lockfile that resolves over http or git; an .npmrc with strict-ssl off or a plain-http registry). Precision on real code is not measured. `roadmap.md` (C2).
- Secret findings are out of R1 scope and moved to X1 (ADR-025 and its amendment of 4 Dec 2026, accepted by Ibrahim Hamdy, delegated). No R1 report claims secret scanning. The rest of C5 is built (ADR-030, ADR-036): pinned KEV and EPSS signals, the owner override, cross-run finding states, and a one-band escalation for an asset the owner declares internet-facing and critical. That declaration is not verified by anything. `roadmap.md`.
- The web app has the sign-in, projects, workspace, upload, scan, report and settings screens (PRs #90, #94, #95, #97, #98 and #100), the GitHub intake screen (#133) and the code-sharing switch in settings (#131), the Playwright journeys (the axe accessibility checks that once ran in the unit suite were removed on 4 Dec 2026 by Ibrahim Hamdy's decision). The seven `web-e2e` journeys answer the API by route interception, and a separate spec runs five journeys against a real backend in `web-e2e-real`; NFR-004 has automated evidence but no third-party audit and no screen-reader pass. `known-gaps.md`.
- Privacy (ADR-019): only deletion is decided (48-hour restore window, then permanent deletion). Model-provider data flow, other retention periods, backups, region and privacy rules are open. The 48 hours is still a minimum rather than a promise: the `maintenance` service in `compose.yaml` runs the purge on an interval (ADR-034), so the data goes at the first pass after the window. `known-gaps.md`.
- Hosting and cost (ADR-018) is the last step of the work and nothing now in progress waits on it. Sequenced after it, and unverified until then: the pilot against a hosted analyser, Docker-host verification, isolation verification on the dedicated host. `docs/adr/README.md`.
- Authentication gaps: no MFA, no email verification, no web reset-confirm screen, registration reveals whether an email exists, a 15-minute lockout can be used for denial of service on a known address, password reset delivery has no retry queue. `known-gaps.md`.
- Sandbox: bubblewrap is tested on CI and the authoring host; the rootless Podman backend is verified on the CI runner only (ADR-040) and a dedicated analyzer host is not verified (both are sequenced after hosting, ADR-018, and stay unverified until then). `known-gaps.md`.
- Licence items: psycopg LGPL-3.0 accepted with a re-review trigger before any distribution (ADR-012); `pgserver` (test only) declares no licence and is still open. `known-gaps.md`.
- A backup and restore smoke script exists (`scripts/backup_restore_smoke.sh`, `docs/foundation/ops-runbook.md`): it dumps the database, restores into a scratch database and compares table row counts. CI runs it in `migration-rollback` against the CI database. It is not a drill: no hosted database, no measured RPO or RTO. This refresh did not run it; it read the CI result. The R6.4 backup procedure is not built (`docs/roadmap.md`).
- Security regression pass run on 5 Dec 2026 by the agent, partial: 492 backend security-relevant tests and the bubblewrap isolation suite passed; the Podman isolation tests, any manual test were not run; the SEC-by-SEC map is `docs/security/sec-invariant-test-map.md` and lists its gaps (`docs/foundation/live-runs/2026-12-05-r1-never-run-checks.md`). Security checklist, unresolved critical security issues, and approved deviations: **PLACEHOLDER (AppSec)**. This draft does not assert that none exist.

## 8. Rollback plan

Scope: a bad R1 build on the local Docker Compose stack, the only deployment the repository defines (`compose.yaml`, `docs/foundation/docker.md`). Nothing in the repository defines staging, production, a registry or release tags, so those steps are **PLACEHOLDER (owner / R1.7)**. Everything below is read from the migration files and `compose.yaml`; the only downgrade the test suite exercises is the full `downgrade base` on an empty database. Per-step downgrades with data in the tables have not been run, so the data-loss notes are read from the SQL, and R1.7's rollback check must confirm them.

### 8.1 Revert the release (code and images)

1. Record the current state first: `git rev-parse HEAD`, `docker compose ps`, and `docker compose run --rm migrate alembic current`.
2. Back up the database before touching it (no automated backup exists): `docker compose exec postgres pg_dump -U postgres -Fc postgres > tracex-before-rollback.dump`, and copy the `data` volume (object store) the same way. Check the dump is non-empty and `pg_restore --list` reads it.
3. Revert the code in git without rewriting history: `git revert -m 1 <merge commit>` for a merged pull request, or check out the last known good commit. Open and merge that as a normal pull request so CI runs on it.
4. Stop the stack: `docker compose down --remove-orphans`. Do not pass `--volumes`; that deletes `pgdata` and `data`.
5. Rebuild from the reverted commit: `docker compose build`.
6. Decide the schema (8.2) before starting. `docker compose up` runs `alembic upgrade head` from the image being started, and an older image only knows its own migrations. If the database is ahead of the image, `alembic` stops with an unknown revision, and the older API must not be started against it until the schema is chosen.
7. Start: `docker compose up --detach --wait`. Verify with `curl -fsS http://localhost:8080/v1/health` and a sign-in followed by `GET /v1/session` (the same smoke test as the `docker` job in `ci.yml`), then `docker compose run --rm migrate alembic current` shows the intended revision.
8. Verify no data was lost where it should not be: row counts of `accounts`, `projects`, `review_runs`, `audit_events` match the step 1 and step 2 record.

Tool, rule or model version rollback (Blueprint runbook "bad release", `08-delivery.md`) means reverting the files and re-pinning: tool pins live in `.github/workflows/ci.yml` and `tool-definitions/*.json`, and `python scripts/version_manifest.py` must exit 0 after the change. There is no runtime switch to disable one rule or tool; **PLACEHOLDER (R1.7)** if the pilot needs one.

### 8.2 Roll back migrations

Command, from `backend/` (alembic config in `backend/alembic.ini`, `TRACEX_DATABASE_URL` set, per `backend/migrations/env.py`), after the step 2 backup: `alembic downgrade <target>`, then `alembic current` must print `<target>`. Go one revision at a time and check between steps. Downgrade to `base` removes every table and is for an empty or disposable database only.

| Downgrade | What it does (from the file) | Data lost or state left behind |
|---|---|---|
| `0013` to `0012` | Drops the `trg_model_connection_verification_history_immutable` trigger on `model_connection_verification_history` (`0013_verification_history_immutable.py`) | No data lost, but the verification history becomes editable and deletable until `0013` is applied again, so a stored verification result can be rewritten. |
| `0012` to `0011` | Renames `model_usage.request_id` back to `provider_request_ref` and drops `provider`, `model`, `status`, `error_code` and `duration_ms` (`0012_model_usage_call_fields.py`) | Rows lose which provider and model were called, how the call ended and how long it took. The table has never been written (nothing supplies a usage sink in the running app), so there is no row to lose; check `SELECT count(*) FROM model_usage` before downgrading. |
| `0011` to `0010` | Drops `model_usage.charged_tokens` and its non-negative check (`0011_model_usage_charged_tokens.py`) | Rows lose the tokens the review was charged, so a review's rows no longer add up to its budget. No row exists yet, for the same reason. |
| `0010` to `0009` | Rewrites `model_connections.status` `model_not_available` to `error` and narrows `ck_model_connections_status` to the earlier list (`0010_model_not_available_status.py`) | A valid key that cannot reach the catalogue model reads as a bad key again. No other data is lost, but the distinction cannot be recovered from the downgraded database. |
| `0009` to `0008` | Drops `model_connection_verification_history` and its index (`0009_verification_history.py`) | Every recorded verification attempt is lost: when a connection was verified, which attempt, with what result and error code. |
| `0008` to `0007` | Drops `verification_attempt_id`, `verification_deadline`, `verified_at`, `verification_error_code`, `verification_duration_ms` and `revoked_at`, narrows the status check, and maps every status outside the older four to `unavailable` (`verifying` to `pending_verification`) (`0008_model_connection_verification.py`) | Every stored verification result, its error code and its duration are lost, and every revoked connection becomes `unavailable` with no revocation time, so why a connection is unusable is gone. |
| `0007` to `0006` | `DROP TABLE finding_overrides` (`0007_finding_overrides.py`) | Every owner override is lost, including the append-only history of who set, changed or removed a priority and why. Findings fall back to the computed priority on the next scan. |
| `0006` to `0005` | `DROP TABLE rate_limit_buckets` (`0006_rate_limit_buckets.py`) | Rate-limit counters are lost; buckets start full again. The table was UNLOGGED, so a crash empties it anyway. No customer data. Code from before PR #19 uses the in-process limiter. Current code on a `0005` database is expected to fail closed with `503 rate_limit_unavailable` on limited routes (read from `known-gaps.md`, not tested). |
| `0005` to `0004` | Restores `ON DELETE RESTRICT` on the `audit_events` and `security_events` project foreign keys, brings back the strict `tracex_forbid_mutation()` that rejects every delete, restores the unique key on `(project_id, object_key, object_version)` on `artifact_versions`, drops `upload_intents.reuse_object_key`, `reuse_object_version` and their check (`0005_project_purge_and_byte_reuse.py`) | The reuse columns and their values are lost. The restored unique key will fail if two artifacts in one project already share an object version (ADR-028 byte reuse); that is read from the SQL, so check with a query before downgrading and expect to stop there. After this step the purge job cannot delete immutable rows, so a deleted project cannot be purged. Audit rows whose project was already purged keep a null `project_id` (the earlier purge is not undone). Projects already purged are gone; no downgrade restores them. |
| `0004` to `0003` | `DROP TABLE idempotency_records` (`0004_idempotency_records.py`) | Every stored first response is lost, so a retry of an earlier request with the same Idempotency-Key runs again instead of replaying. Code from A2 (PR #15) onward needs the table. |
| `0003` to `0002` | Drops `password_reset_tokens`; drops `email`, `password_hash`, `failed_login_count`, `locked_until` and their constraints from `accounts`; re-adds `issuer` and `subject` filled with `password-auth` and the account id (`0003_password_auth.py`) | Emails and password hashes are lost for every account, and the data cannot be rebuilt from the downgrade. No account can sign in with email and password afterwards, and the database is back in the OIDC-shaped schema ADR-015 replaced. Treat this step as a one-way door. |
| `0002` to `0001` | Drops the immutability triggers and `tracex_forbid_mutation()` (`0002_immutability_triggers.py`) | No data lost, but evidence, audit and report tables become editable until `0002` is applied again. |
| `0001` to `base` | Drops every table (`DROPS` in `0001_r1_core.py`) | Everything in the database is lost. Only `test_downgrade_to_base_and_back` covers it, on an empty database. |

Not tabulated: the downgrades above `0013` (`0014` to `0021`, which add agent and activity tables, the shared review budget, asset exposure, the model connection pin on a run the account code-sharing column and the job request id column). Read each file in `backend/migrations/versions/` before downgrading past `0013`; `migration-rollback` in CI applies and reverses all of them on an empty database, which says nothing about rows.

State outside the database that a downgrade does not touch: the object store in the `data` volume (uploaded ZIPs, artifacts, reports' stored objects), which only the purge job deletes; the session and CSRF configuration; the `.env` secrets. After a downgrade, objects may exist that no database row refers to. Restoring means `pg_restore` of the step 2 dump into an empty database and starting the matching image.

Roll forward is `alembic upgrade head` from the image built from the commit that owns the head revision.

- Rollback check run on 5 Dec 2026 by the agent, locally, on a database with a real completed scan (56 rows): `alembic downgrade -1` gave `0020`, `alembic upgrade head` gave `0021`, row total 56 before and after. One step only and not on a release build (no release commit exists yet): `docs/foundation/live-runs/2026-12-05-r1-never-run-checks.md`. **PLACEHOLDER (R1.7)**: the same check on the release commit.
- Backup and restore drill run on 5 Dec 2026 by the agent, locally, with real rows: 50 tables restored with identical row counts, 195,313 byte dump, 0.55 s. This machine and this size only: no RTO for any host, and no RPO was measured because no backup is scheduled. The Blueprint's 24 h and 4 h remain targets. A drill on a host belongs to the hosting stage, which is outside the R1 release scope (ADR-018).

## 9. Sign-off

Required by `TraceX_Blueprint/08-delivery.md`: Product, Platform, AppSec and Evaluation approve. A release is blocked by an unresolved critical security issue, failed scope isolation, an unapproved licence, a broken migration or missing mandatory evidence. Three approvals were given on 5 Dec 2026 (Product, Platform, AppSec) and each is a closure sign-off, not a release approval. Evaluation was **not signed: not run**. No release exists.

| Role | Reviewer | Date | Decision | Scope, gaps and residual risk written into this row |
|---|---|---|---|---|
| Product | إبراهيم حمدي | 5 ديسمبر 2026 | القرار: معتمد — إبراهيم حمدي، 5 ديسمبر 2026 | Signed for the scope as it is: R1 as closed on 5 Dec 2026, a source-scan product with rules, tools and specialists that ran, with the limits in section 7 and section 0. Limits: the benchmark was **not run** and no quality figure exists; the pilot was deferred by the reviewer; the model path has only the 5 Dec 2026 live checks (the first source-shown scan and the SEC-004 check) and the three attempted HM cases, none measured; hosting-dependent items (staging, backup and restore drill, isolation on a dedicated host) are a later stage; the seven-arm pilot is a later stage. Not a release approval. |
| Platform | إبراهيم حمدي | 5 ديسمبر 2026 | القرار: معتمد — إبراهيم حمدي، 5 ديسمبر 2026 | Signed against commit `15d96d0fa33a9e206bdd6647880133e346098020`, the commit the runs used. The release commit adds only this record and evidence files, not code; the frozen configuration digest `bafb76c0adb0a1da29d689941e233b35ff4a35007ebf40065106500ef9cfb76e` covers `backend/src`, `rules`, `tool-definitions`, `configs` and the runner, and it matches the release commit's code. The release commit itself is not what was signed, and it cannot name its own SHA. Migration head `0021`. Not done: image digests, a rollback check on a release build, a backup and restore drill, any hosted deployment. |
| AppSec | إبراهيم حمدي | 5 ديسمبر 2026 | القرار: معتمد — إبراهيم حمدي، 5 ديسمبر 2026 | Three invariants are partly covered, and the residual risk in each was accepted by the reviewer on 5 Dec 2026. (1) SEC-002: no forged-tool-request test exists, and R1's model has no tool path. (2) SEC-010: fail-closed and cancel are tested, no authorization-layer outage test exists. (3) SEC-004: one live run, one model, not a rate; stronger injections are untested; the unescaped-locator injection found on 5 Dec 2026 is fixed and has tests. Evidence: `docs/security/sec-invariant-test-map.md`. This row claims only what that map shows was run; the Podman isolation tests and any manual test were not run. |
| Evaluation | PLACEHOLDER (owner) | none | **Not signed. Not run.** | The pilot was deferred by Ibrahim Hamdy on 5 Dec 2026 and no benchmark exists. This row does not say the evaluation gate was met. |

## 10. Placeholders waiting on others

| Section | Item | Waiting on |
|---|---|---|
| 1 | Release version string and release commit | R1.7 |
| 2 | Digests recomputed at the release commit; any promotion from `experimental` | R1.7 |
| 3 | Real model provider and model versions | R1.3 |
| 3 | Prompt and profile versions | R1.5 |
| 3 | Pilot effective configuration digest; image digests | R1.7 |
| 4 | Migration head at release; migration and rollback test on real rows | R1.7 |
| 5 | CI run id, commit and conclusion on the release commit | R1.7 |
| 6 | Entire benchmark report | R1.7 pilot, Evaluation |
| 7 | Security checklist, unresolved critical issues, approved deviations | AppSec |
| 8 | Staging or production rollback steps; rollback check; backup and restore drill | Platform, R1.7 |
| 9 | Reviewer, date and decision for four roles | Product, Platform, AppSec, Evaluation |
