# Quality

What is tested, how it is tested, and what the tests do not prove: the test families and the journeys that matter, the
security invariants and the tests that hold them, the web regression checklist and the accessibility audit. A test that
has not run is never reported as passed, here or anywhere else.

## Test families and priority journeys

Canonical test families are recorded on this page; the phases that own them are in [Blueprint 07-delivery](blueprint/07-delivery.md). Use unit, contract, migration, integration, end-to-end, security, isolation, concurrency and recovery tests. Record command, commit, environment, observed result and limitations. Keep actual provider and GitHub checks separate from mocked tests. Do not report unrun checks as passed.

Priority journeys: authentication and project isolation; ZIP/GitHub parity; source and dependency routing; deterministic and hybrid report flow; model opt-in and redaction; tool failure and partial results; cancellation and budget persistence; migration rollback and restore. See [security invariant map](quality.md) and [web checklist](quality.md).

## CI: what runs, and what a green run does and does not prove

`.github/workflows/ci.yml` lists its jobs. `changes` decides which areas a pull request touches and every other job runs
or skips on that answer; a change to `.github/workflows/` itself counts as "everything", so the whole pipeline runs.
`ci-required` is the single check branch protection asks for: it asks every other job for its result, refuses a job that
ran and did not succeed, refuses a run where every job was skipped, and refuses a skip by name for the jobs that must
not skip (`contract`, `security-catalog`, `docs-paths`, `env-example`, `tree-facts` and `traceability` have no
condition, and `backend-static` has to run when the npm dependencies or the version manifest changed).

The selection is a pull-request rule. A push to main has no pull request to have run the pipeline, and a merge commit is
not the head that was tested, so on main the `changes` job selects the backend and the frontend and every job gated on
them runs; `ci-required` gates main on `backend` and `web`. One job is pull-request only on purpose: `change-size`
measures the diff under review, which a push no longer has. A green main run therefore covers the documentation,
traceability, tree-facts and env-example gates and not the size gate.

| Job | What a green run proves |
|---|---|
| `backend-static` | ruff, mypy over `backend/src`, the OpenAPI export matches the app, the authorization matrix agrees with the policy table and the running app (the same command the Makefile runs), the version manifest agrees with the lock files, the advisory snapshot is current, the compose file parses, the workflow and compose files lint, the shell scripts pass shellcheck |
| `backend-tests` (four shards) | the backend suite, split by test id across four machines, with the pinned analyzer binaries and a real PostgreSQL |
| `backend` | the static job and all four shards passed, and the shards together ran exactly the ids a full collection finds, each once |
| `tool-e2e` (two parts) | every test file that asks for a real binary, with semgrep, osv-scanner, gitleaks and trivy at their pinned versions; a skip that does not name a credential fails the part |
| `tool-e2e-cover` | the two parts add up to the whole selection, no file in both and none missing |
| `web`, `contract`, `web-e2e`, `web-e2e-real` | the frontend's lint, types, unit tests and build; the generated types match the contract; the mocked and the real browser journeys |
| `isolation` | the analyzer sandbox's own suite against bubblewrap and against rootless Podman, plus one real Semgrep scan through the container |
| `docker` | the compose stack builds, cold-starts three times, passes the HTTP smoke test and one real scan, and survives a stop and start |
| `secret-scan` | gitleaks over the commits a pull request adds (all of main on a push) and over the working tree, with the finding count on the job summary |
| `coverage-matrix`, `change-size`, `docs-paths`, `env-example`, `tree-facts`, `migration-rollback`, `traceability` | the coverage page agrees with the registry; the change is not larger than the limit; every document names paths that exist; `.env.example` names every setting the code reads and no name it does not; the figures [tree-facts.md](tree-facts.md) quotes are the tree's, and every advisory export has a capability that reads it; a migration upgrades, downgrades and upgrades again and a dump restores; every requirement row names something that exists |
| `security-catalog` | the generated web catalogue (`frontend/src/generated/security-catalog.ts`) matches the registry; it has no condition, so a skip means the check did not happen rather than that it was not needed |
| `corpus-owasp-python`, `corpus-near-miss`, `coverage-patch`, `dependency-audit` | the two corpora score what they scored before; a patch's coverage is measured; the dependency audit reports what it finds |
| `skip-report` | nothing: it prints every skip with its class, says how many shard and tool lists it read, and exits zero |

Two coverage thresholds exist, and they measure different things. `scripts/patch_coverage.py` requires 90% of the
executable lines a change adds in `backend/src/` and `scripts/` to be covered by the tests that change adds, which is
the `coverage-patch` job and says nothing about the backend as a whole. The frontend has a suite-wide threshold in
`frontend/vite.config.ts` (87% statements, 81% branches, 87% functions, 90% lines over `src/**`). There is no
whole-backend coverage baseline, and nothing here claims one.

The shard split is by test id, not by file. `backend/tests/conftest.py` sorts the collected ids and keeps every n-th one,
and each shard writes the ids it ran to a file that the aggregate compares with its own full collection. A file can
therefore be split across shards, and renaming or moving one changes which shard a test lands in without changing what
runs. The tool tests are split the other way, by file, because each part pays the same fixed cost for the binaries: the
selection is `grep -rlE 'needs_tools|importorskip|shutil\.which' tests/*.py`, so a new file that mentions any of those
three joins that job whether or not it needs a binary.

### Running the suite locally

The suite is run as `python -m pytest` from `backend/`, not as the `pytest` console script. Most of the files import
from `tests.*`, and [tree-facts.md](tree-facts.md) generates which module each one imports and how many files do it
rather than quoting the counts here; `tests` is a PEP 420 namespace package with no `__init__.py`, so it resolves only
because `python -m pytest` puts the working directory on the path. Run the console script instead and collection fails
with `ModuleNotFoundError: No module named 'tests'`, which was measured on `895622f`. The rest of the command, including
the analyzer binaries that some modules want, is in the [README](../README.md).

### What a green run does not prove

- **A green documentation-only pull request is evidence of the jobs it selected, not of the suites it skipped.** A change
  that touches only `docs/` selects neither the backend nor the frontend area, so `backend`, `web`, `web-e2e` and the
  rest are skipped, and `ci-required` treats a skip as "not needed for this change" and passes. That run proves the
  documentation gates - `docs-paths`, `env-example`, `tree-facts`, `traceability`, `security-catalog`, `contract` - and
  nothing about the backend or the frontend. It does not show that the suites pass at that head, so a row in
  [requirements-traceability.md](requirements-traceability.md) that claims a suite's proof has to sit on a head whose
  own run executed it. This is a pull-request property only: a push to main runs the backend and frontend jobs, as the
  section above says, and the separate event-gated skip on main is `change-size`.
- **A skip is only as good as the gate that reads it.** `scripts/check_skips.py` fails a shard when a skip reason's class
  is `tool` or `unexplained`, and it takes that class from `scripts/report_skips.py` rather than keeping a list of its
  own, so the gate and the report cannot read one skip two ways. `tool` is an install that broke; `unexplained` is a
  reason nothing has classed, which is the shape of a fifth tool whose wording no pattern names. A credential skip, a
  platform skip and a version skip still pass: the first is expected in CI, and the other two are properties of the host,
  though a reason that reads as a host property and names a tool in the same breath is classed as the host property.
  Closed on 9 December for the failure recorded in
  [the CI record](records/ci-failures/2026-12-07-tool-tests-that-never-ran.md), where a skip for a tool the patterns did
  not name was counted as "other" and passed.
- **`skip-report` is a report, not a gate.** It downloads the four shards' skip lists and the three `tool-e2e` parts'
  and runs `scripts/report_skips.py`, which prints every skip with its file, line and reason and classifies each as
  credential, platform, version, tool or unexplained. A reason nothing matches is printed as unexplained with its raw
  text rather than folded into a neighbouring class. It is told to expect four shard lists and three tool lists, so a
  shard or a part that died before uploading is named as missing instead of leaving a short report that reads as the
  whole set. It is not in `ci-required`'s needs and it exits zero, so it cannot block a merge.
- **A green run on a laptop is not a green run of the product.** On a host without the analyzer tool root, 243 of the
  266 skips in a full run are that one cause: every static-analysis test skips, so semgrep, osv-scanner, gitleaks and
  trivy behaviour is not exercised at all, and the tests that pass say nothing about it. The other 23 ask for a
  credential. CI installs the tool root and runs the first group, so numbers from a local run and numbers from CI are
  only comparable when the tools are installed. The real fix for the gap is the CI image, not this work; what this work
  does is make a skip reason name which of the four things was missing - the tool root, a binary in it, bubblewrap, or a
  credential - instead of blaming bubblewrap for a missing tool root.

### What proves REQ-029

REQ-029 is proved by the SARIF export agreeing with the JSON export of the same review, and the evidence has to be a
hosted run at the head that carries the claim, not a local one. `backend/tests/test_s1_3_sarif_parity.py` compares the
two exports field by field, validates the document against the vendored OASIS SARIF 2.1.0 schema, and requires the
document to be byte-identical after the live findings and occurrence rows are changed, so the document is invariant to
the rows a row-reading renderer would have consulted; `backend/tests/test_sarif_route.py` holds the route's access
answers. `backend-tests` runs both, and `traceability` and `docs-paths` hold the row and the links that point at them.
What it does not prove: that the screen's button is reached in a browser, which is `web-e2e`'s, and nothing about a
document rendered from a body other than the one the review stored. One consequence worth stating, because it is how a
claim can end up unsupported: the job list is chosen from the paths a change touches, and a change that touches only
`docs/` schedules no backend job at all, so a row that claims this proof has to sit on a head whose own run executed
these tests.

## Grouping the test suite by domain: the plan, with the moves held

The restructure's plan asks for the test files grouped by domain. This batch does not move them: BE-03 is adding files
under `backend/tests/` at the same time and a move would collide with that branch. The plan a later batch runs follows.

The eight domains are the plan's own: API, auth and authorization; limits, rate and pagination; intake and GitHub;
runtime and worker; model and agent; report and security; persistence and retention; frontend integration (which lives in
`frontend/e2e/`, not here).

**Grouping by file name does not work.** Both counts in this section are from the branch that made the pass, not from
the tree today: [tree-facts.md](tree-facts.md) carries the test tree's current size. A pass with name patterns put 81 of
the 166 files in at least one domain and
left 85 matching none. `test_r15_*` (14 files) is the R1.5 review work spread over every domain, `test_upload_*` is
intake and limits at once, and `test_check_*.py` tests the scripts in `scripts/`. The mapping has to be built from what a
file imports and exercises, file by file, with the eight domains as the only allowed answers.

A move is safe only when all of these hold in the same change:

1. **Discovery.** `python -m pytest tests` collects the same ids before and after, compared as a set rather than a count.
2. **Imports.** 101 files import from `tests.*`, so a moved file breaks every importer by name; the move has to update
   them in the same change, and the aggregate's collected-versus-ran comparison is what proves nothing was lost.
3. **Fixtures.** `conftest.py` and `helpers.py` are imported as `tests.conftest` and `tests.helpers`; moving them
   renames 68 import lines, and the `fixtures/` directory is found by path.
4. **Sharding.** The split is by test id, so every moved file changes ids and therefore which shard a test lands in;
   the comparison in the `backend` job is the evidence that the shards still add up to a full collection.
5. **Tool selection.** The `tool-e2e` grep must still find every file that needs a binary, and must not gain one that
   does not.
6. **No `__init__.py`.** `backend/tests/` has none, and adding one changes every test id in the suite.

Nothing in this batch depends on the grouping. The moves are the only part of it that can collide with BE-03, and they
stay held until it lands.

## Security invariants and the tests that hold them

Source of the invariants: `docs/blueprint/06-platform-security.md`, "Invariants" (SEC-001 to SEC-006, SEC-009 and SEC-010). The threat-to-control mapping that used to sit beside it in the design is this page: the control is a row here only when a test exercises it. Made by the agent by reading the test names and, where a name was not enough, the test body, then running the files listed (see the live-run note for what passed). The tests written for Z7 name their invariant in the file name and the docstring (`test_sec002_*`, `test_sec004_*`, `test_sec010_*`), but nothing in the code or CI enforces the link, so the rest of this map is still a reading. A "covered" row means a named test exercises the negative case in the third column; it does not mean the invariant is proven. A gap stays a gap.

| ID | Invariant | Phase 1 status | Tests that cover it | Gap |
|---|---|---|---|---|
| SEC-001 | identity and project scope on every read and write | Covered | `test_authorization_matrix.py::test_cross_account_is_404_and_indistinguishable` and `test_matrix_covers_every_registered_route` (every route against the policy table); `test_api_flow.py::test_cross_account_cannot_touch_assets_or_scans`; `test_upload_hardening.py::test_cross_account_intent_is_not_found`, `test_intent_from_another_project_cannot_be_used`, `test_bytes_are_never_reused_across_projects`; `test_multi_tenant_concurrency.py::test_two_tenants_writing_and_reading_in_parallel_never_cross` and `test_a_parallel_cross_account_read_never_answers_with_the_other_tenants_row` (two tenants, eight threads, writes and cross-reads interleaved, every row checked for the account that created it) | Still one database and one process: no test runs two hosts against a shared store, and none exercises a read replica. |
| SEC-002 | agent output never grants tool or data authority | Covered | `test_sec002_forged_tool_request.py` (a tool call at the top level of the answer, under any of seven names, fails the task after one repair and publishes nothing; a tool request nested in a candidate is refused; a request written inside a text field is stored as prose and adds no field; the reviewer path refuses the same way; the repair message names the field and never repeats the request); `test_r15_gate.py` (a model claim over lines or files the evidence does not touch, an unknown ref, another weakness's evidence, or a profile that may not propose is dropped); `test_r15_closeout.py::test_an_agent_claim_the_policy_rejects_at_e0_is_stored_but_never_published`; `test_d5_units.py::test_symlink_is_refused...` and `test_d7_model_scope.py` (the model sees only planned, non-symlink files) | The refusal is the closed output schema (`extra="forbid"`): the model layer has no dispatch to refuse at. No live model has been asked to emit a tool call, so there is no rate for how often one tries. |
| SEC-003 | only pinned registered tools and approved settings run | Covered | `sandbox/tests/test_isolation.py::test_unregistered_tool_and_bad_ids_are_rejected`, `test_arbitrary_command_and_unlisted_env_are_rejected`, `test_live_profile_is_refused`, `test_limits_can_only_be_tightened`; `test_registry_manifests.py` (unlisted rule, wrong tool pin, duplicate ids rejected); `test_rule_packs_e2e.py::test_scanner_settings_inside_the_uploaded_repository_do_not_change_the_result` and `test_a_nosemgrep_comment_alone_cannot_suppress_a_finding` | Repository submodules are named in the policy; I found no test for them. |
| SEC-004 | artifacts and memory are untrusted data, never instructions | Partly covered | `test_sec004_injection.py` (instruction text in source stays inside the fence; a hostile package name stays in its own JSON-string field; a hostile path cannot forge a file header), the older fence tests `test_d5_units.py::test_file_content_cannot_close_the_source_fence` and `test_r15_fixes.py::test_m3_a_newline_in_a_path_cannot_forge_a_fence_header`, `test_sec004_injection.py::test_a_rule_id_from_scanner_output_cannot_add_a_line_to_the_context` and `test_a_weakness_id_from_the_record_cannot_add_a_line_to_the_context`, and one live run (`test_sec004_live.py`, `docs/records/live-runs/2026-12-05-sec004-injection.md`) | The check found two real holes, each fixed in the change that found it: locator fields unescaped in the model context, then the rule id and weakness id interpolated unquoted on the observation line and in the weakness record. The live half is one run, one model, one injection wording: the model did not obey, which is not a rate. Not tested: injection in README or comments of other file types through the live path, a stronger or multi-step injection, and the cross-run "persistent instruction" case (Phase 1 has no cross-run model memory, so it does not apply yet). |
| SEC-005 | secrets never in public responses or telemetry; minimal provider context | Covered | `test_d2_verification.py::test_secret_never_in_logs`, `test_secret_never_in_responses`; `test_d7_redaction.py::test_a_planted_secret_in_source_reaches_no_log_row_report_or_status` and the shape tests; `test_foundation_units.py::test_log_redaction_canary`; `test_auth_password.py::test_token_and_password_never_logged_stored_or_audited`; `test_d7_model_scope.py` (secret shapes replaced before text leaves, no symlinks) | Redaction is shape-based: a secret of a shape not in the list is not caught. Provider-side retention (ZDR) is outside this test and is a deployment decision. |
| SEC-006 | exact-base, exact-diff approval for changes | Not applicable to Phase 1 | None. No Phase 1 code changes a repository (write grants start in Phase 4). `test_github_installations.py` and the App's read-only permissions are the only related evidence. | Not a gap for Phase 1, a gap for Phase 4. |
| SEC-009 | fenced current lease for writes | Covered | `test_r15_closeout.py::test_l6_a_stale_worker_cannot_publish` and `..._cannot_commit_static_analysis`; `test_stop_and_job_states.py::test_a_worker_holding_no_claim_is_refused_with_a_stale_lease`, `test_the_heartbeat_and_the_finish_of_a_lost_claim_are_refused_the_same_way`; `test_foundation_units.py::test_lease_claim_fencing_and_reclaim`; `test_lease_reclaim.py` | Fencing is tested on one Postgres, not across hosts. |
| SEC-010 | checks fail closed; cancellation ends outstanding work | Partly covered | Fail closed: `test_stop_and_job_states.py::test_a_run_whose_tool_failed_with_no_stop_still_fails`, `test_r15_closeout.py::test_l3_an_untyped_exception_from_the_model_path_fails_the_run_keeps_static_results_and_publishes_no_report`, `test_tool_error_policy.py` (PR #189, a crash is never swallowed). Cancellation: `test_tool_cancel.py`, `test_stop_and_job_states.py::test_a_run_stopped_while_its_tool_was_cut_off_ends_cancelled`, `test_isolation.py::test_wall_clock_timeout_kills_process_tree` | `test_sec010_authz_fail_closed.py` makes the session store itself fail: a read is denied and returns no project data, a mutation is denied and writes nothing, a project read returns no body, and a failed check is never read as anonymous access. | The outage is asserted as "denied" (5xx, no data, no write), not as a specific status code with a contract. |

### Threat matrix rows that apply to Phase 1

| Threat | Status | Evidence |
|---|---|---|
| Cross-account project access | Covered | SEC-001 tests above |
| Session theft or cross-site mutation | Covered | `test_authorization_matrix.py::test_mutation_requires_origin_and_csrf`, `test_auth_password.py::test_login_sets_hardened_cookie_and_session_works`, `test_session_rotates_on_login_and_old_session_dies`, `test_api_core.py::test_csrf_and_origin_enforced` |
| Malicious archive or object substitution | Covered | `test_upload_hardening.py` (absolute and `../` paths, ratio, size, entry count, substituted bytes, digest pin) |
| Tool privilege escalation | Covered on bubblewrap, Podman unrun here | `test_isolation.py` (forbidden actions, host secrets cleared, host listener unreachable, memory, CPU, wall clock, output links). Two scratch-cap tests are skipped on this host (old bubblewrap). Podman runs on CI only (ADR-040). |
| Prompt injection in source or tool output | Partly covered | SEC-004 (deterministic half covered, live half one run) |
| Persistent untrusted instructions | Not applicable to Phase 1 | no cross-run memory |
| Model key or customer data leakage | Covered | SEC-005 tests |
| Stale worker write or duplicate publication | Covered | SEC-009 tests |
| Vulnerable dependency in TraceX | Partly covered | `test_version_manifest.py`, CI `image-scan` job (not run by me) |
| Data loss or unavailable service | Local only | the data is a Docker volume on the owner's machine; `scripts/backup_restore_smoke.sh` restores a copy and has run in CI against an empty schema and against a populated one (`docs/records/2026-12-26-req-027-restore-drill.md`), but not on the machine that runs the stack (`docs/gaps.md`) |

### What this means for AppSec

Gaps closed on 5 December 2026 by tests: SEC-002 (forged tool request), SEC-010 (authorization-layer outage), the multi-tenant concurrency gap on SEC-001, and the tool-output half of SEC-004, which found two escaping holes that are fixed. Still open for Phase 1: the live half of SEC-004 (one run, one wording, no rate), submodules (SEC-003), and the code-shape limits each row names. SEC-006 is a later-phase invariant. This map is evidence for the AppSec reviewer. It is not the checklist, it states no "no unresolved critical issues", and it does not sign anything.

## Web regression checklist

B7 is the Phase 1.6 frontend regression pass. This checklist says what was done on this branch, what was run, and what was not. A ticked item names its evidence. An unticked item is open and says why.

Prepared by Malak Saber on 4 December 2026 on a branch that starts from `main` at 4a4e783, which includes pull request #155. The unit, lint, typecheck and build checks were run again on the rebased branch. The browser runs (Chrome) were made on the same web sources before that rebase, which changed none of them: that rebase brought no web file in.

Open items are not signed off.

Checked against the record on this page:
each ticked item names its evidence, the one unticked item is the accepted note it says it is, and the out-of-scope
items are a scope decision and not a pass. The limits stated above stand as written: run 1 was hollow, 1 of 5 calls
in run 2 was malformed, ZDR is not proven, and no physical phone, WebKit, Firefox or screen reader was checked. The

### Scope (decided 4 Dec 2026)
Ibrahim Hamdy decided that only Chromium (Chrome and Edge) is in scope for B7. WebKit, Firefox and screen reader checks are out of scope by that decision, and so are automatic axe accessibility checks, which were removed. This is a scope decision, not a pass: nothing here claims those engines or a screen reader were checked. Earlier drafts of this page listed WebKit and Firefox runs and axe runs made on the author's machine; those lines were removed with the decision and are not claimed. Chromium items below stay open until each has run.

### Unit and component

- [x] Typecheck, lint, production build: clean. `npm run typecheck`, `npm run lint`, `npm run build` in `frontend`.
- [x] Unit suite: passes (`npx vitest run` in `frontend`). The axe unit checks that ran before were removed with the axe dependency, see Scope; the count of tests is therefore lower than in the earlier draft of this page.
- [x] Tests for the forms that had none: create project (`frontend/src/modules/projects/project-form.test.tsx`), add connection (`frontend/src/modules/models/connection-form.test.tsx`), upload panel refusals and failures (`frontend/src/modules/intake/archive/upload-panel.test.tsx`), sign-in panel edges (`frontend/src/modules/authentication/auth-panel.test.tsx`), and the helpers (`frontend/src/shared/utilities/helpers.test.ts`).
- [ ] The rotate-key form and the GitHub installation form were already covered by `app.test.tsx` and `intake.test.tsx`; they were not extended.

### Browser journeys (mocked API), Chromium

- [x] The installed Chrome channel, version whatever that machine's browser reported at the time: `e2e/journeys.spec.ts` and `e2e/regression.spec.ts`, 14 passed, run by the author on their machine on 4 December 2026. The version was not recorded, and this page does not name one: from now on the `web-e2e` job prints the Playwright browser version and the installed Chrome version into its log and its step summary, so a run records its own browser. CI runs the same specs on Chromium in the `web-e2e` job.
- [x] Real-backend journeys (`npm run test:e2e:real`): CI's `web-e2e-real` job runs them on Chromium and is a required check on every pull request that touches the frontend or the backend, and on every push to main. When it fails, the run's summary lists every ERROR record the API wrote, with its logger, request id and traceback, and the artifact holds the page's trace and the whole API and worker log. They were not run locally (the author's machine has no PostgreSQL server, no root, Python 3.10 and no semgrep or osv-scanner). That is CI's run, not a local one.
- Edge: covered by the Chromium engine as a scope decision by Ibrahim Hamdy (Chromium only), not a separate Edge run.
- Physical phone: not run, out of scope under the Chromium-only decision.

### Accessibility fixes kept

- [x] Two defects found by the earlier axe audit were fixed in code and stay fixed: the Rotate key button name (2.5.3) and the keyboard-unreachable coverage table scroll region (2.1.1).
- `e2e/a11y-tree.spec.ts` (landmarks, headings, control names) was removed by Ibrahim Hamdy's decision on 4 Dec 2026: it stood in for a screen reader check, which is out of scope.
- No automatic accessibility check runs in the unit suite: the axe check there was removed on 4 Dec 2026 by Ibrahim Hamdy's decision. The browser suite runs one: `frontend/e2e/a11y.spec.ts` reads 12 screens in both themes with axe-core 4.14.1, and a serious or critical violation fails it.

### Real-model journey

- [x] Run twice on 4 Dec 2026 at commit 20d3914 with a real OpenRouter key and the free `nvidia/nemotron-3-ultra-550b-a55b:free` model, through the development-only no-ZDR path (`TRACEX_E2E_ALLOW_NO_ZDR=1`). Nothing was spent. Evidence: `docs/records/live-runs/2026-12-04-real-model-journey-notes.md`, `2026-12-04-real-model-journey-run1-capped-hollow.md` and `2026-12-04-real-model-journey-run2-free-nemotron.md` (both Playwright runs passed). The spec is `e2e/real/model-journey.real-model.spec.ts`, the how-to is `real-model-journey.md`.
- What the two runs show: **run 1 was hollow.** It passed, but all 3 calls were `rate_limited` (the free daily cap), 0 tokens, and the spec only needs more than 0 calls, so a pass there does not show a model answered. **Run 2 answered:** 5 calls, 8,780 tokens, 4 of 5 completed and **1 of 5 was `malformed_response`**; the run state was `partial` (AGT-003 left 1 of 3 candidates unreviewed, AGT-001 saw no source because code sharing is off on purpose, AGT-002 skipped for lack of a lockfile).
- What it does not prove: the shipped zero-data-retention policy (**ZDR is not proven**: the requirement was off, on a free endpoint), the quality of any answer, behaviour under rate limits, a paid endpoint, or any provider other than OpenRouter.

### Status: complete for the Chromium scope

B7 is complete for the scope Ibrahim Hamdy decided on 4 Dec 2026: Chromium only. Edge is covered by the Chromium engine, not run separately. Out of scope by that decision, and not checked: a physical phone, WebKit, Firefox and a screen reader. Complete here means every item above is ticked or is an out-of-scope decision with its reason; it does not mean those engines work. The one unticked item (the rotate-key and GitHub installation forms were not extended) is an accepted note, since `app.test.tsx` and `intake.test.tsx` already cover them.

### Not touched on purpose

ADR statuses are unchanged.

### Screens added by the Foundation 0 / Phase 1 gap review (5 December 2026)

Prepared by Malak Saber on 5 December 2026 on the branch `feat/web-foundation0-phase1-gaps`. Each item names the run
that backs it. The unit, lint, typecheck and build checks below were run on every commit of the branch; the browser runs
named here are the two suite runs described in the previous sections, plus the new journeys in the same suites.

- [x] Typecheck, lint, production build and the generated-type check: clean on every commit of the branch (`npm run typecheck`, `npm run lint`, `npm run build`, `npm run check:types` in `frontend`).
- [x] Unit suite: passes. The count is what `npx vitest run` in `frontend` reports and is not repeated here, because it goes stale with every test added; the files follow the modules, one per screen. The files follow the modules now, one per screen or per rule: the reset screen (`frontend/src/modules/authentication/reset-confirm.test.tsx`), the landing page (`frontend/src/modules/landing/pages/HomePage.test.tsx`), a finding (`frontend/src/modules/assessments/findings/finding-detail.test.tsx`), the evidence explorer (`frontend/src/modules/assessments/evidence/evidence-explorer.test.tsx`), the project sections and the New Project action (`frontend/src/modules/projects/project-navigation.test.tsx`), the reviews list (`frontend/src/modules/assessments/history/reviews-list.test.tsx`), rename (`frontend/src/modules/projects/rename-project.test.tsx`), delete and restore (`frontend/src/modules/projects/delete-restore.test.tsx`), asset exposure and criticality (`frontend/src/modules/intake/assets/asset-declaration.test.tsx`), and the boundary rule itself (`frontend/src/testing/architecture.test.mjs`).
- [x] Mocked browser journeys, Chromium, all passing at the head of the branch, in the spec files under `frontend/e2e/` (the count is the run's, not this page's): `e2e/reset.spec.ts`, `e2e/landing.spec.ts`, `e2e/findings.spec.ts`, `e2e/evidence.spec.ts`, `e2e/navigation.spec.ts`, `e2e/project-lifecycle.spec.ts`, `e2e/coverage.spec.ts` and `e2e/defects.spec.ts`. The new specs pass on the machine this branch was written on, and `web-e2e` runs the same suite in CI.
- [x] Reflow at 320px: `e2e/regression.spec.ts` now walks the reviews page, the inventory, a finding's detail, the evidence explorer and the workspace carrying a long asset name, in addition to the screens it already covered. No screen scrolls sideways.
- [x] Real-backend journeys, Chromium: `e2e/real/reset.real.spec.ts` (an unknown reset token is refused and signs nobody in), `e2e/real/evidence.real.spec.ts` (a real review's stored evidence is read and one row opened) and `e2e/real/inventory.real.spec.ts` (a real snapshot's inventory is read and its files listed). CI's `web-e2e-real` job runs them; they were not run on the author's machine, which has no PostgreSQL server, no Semgrep and no worker.
- [x] Accessibility pass on the new screens: recorded screen by screen in this document under "Screens added after this audit", with the two faults it found fixed in code.
- [ ] No screen reader session was run on the new screens, and no automatic accessibility check runs (both out of scope by the earlier decision, unchanged here).
- [x] The coverage and files view is `/projects/:projectId/coverage`, and `/projects/:projectId/inventory` is its
  compatibility address, kept so an old link still lands somewhere true. It is on this branch: unit tests in `frontend/src/modules/assessments/coverage/coverage-files.test.tsx`, a mocked journey in `frontend/e2e/coverage.spec.ts`, and its row in the accessibility record.
- [ ] The rename, delete and restore journeys run against a mocked API only; there is no real-backend twin for them, because the delete path in a real stack needs a purged project to be cleaned up afterwards and this branch does not add that fixture.
- [ ] Restore is reachable only from the tab that deleted the project. The delete notes the restore window in that tab (`frontend/src/modules/projects/restore-window.ts`), because a deleted project answers 404 to every read and the API cannot list one. After a reload, in another tab, or on another machine the project is out of reach until it is purged; this is a limit of the app, not an oversight in the delete screen.

## Web accessibility: the manual audit

This audit was written when an automated axe check ran over the four signed-in screens in the unit suite (`a11y.test.tsx`). That check was removed on 4 Dec 2026 by Ibrahim Hamdy's decision, so the unit suite no longer runs one; the browser suite added later (`frontend/e2e/a11y.spec.ts`) covers serious and critical violations on 12 screens in both themes, and this manual pass remains the evidence for everything an automated check cannot judge. It could not judge colour, target size, focus order or keyboard behaviour even when it ran.

Audited on 4 December 2026 against `main` at 7c67cd8 plus the fixes merged in the same pull request as this document. A headless Chrome build on Linux, at whatever version that machine reported at the time (it was not recorded, and this page does not name one; the `web-e2e` job now prints its browser version into its log and step summary), against the app served by `vite` with the demo API. Six screens: sign in, projects, project workspace, scan, report, settings. Viewports: 1440x900 and 1280x900, then 640px and 320px for reflow, in both colour schemes.

This was a manual pass with no recorded artifact: no screenshots, no trace, no automated report and no script output are committed with it, so the measurements below cannot be re-derived from a file. What is recorded here is the pass's own account.

### How it was measured

Colour and geometry were read from the rendered page rather than from the token file, so what is recorded is what a browser paints:

- every element with its own text node, its computed colour and its effective background (ancestors composited in order, alpha included), compared against 4.5:1 for normal text and 3:1 for large text;
- every interactive element for an accessible name, taken from `aria-label`, `aria-labelledby`, its `<label>`, its text or its `alt`;
- every interactive element's box for the 24x24 minimum, with the inline-text exemption applied;
- `documentElement.scrollWidth` against `clientWidth` at 320px and 640px;
- a 16-step Tab walk per screen recording the focused element, its outline width and style, and whether the sticky header covers it;
- the drawer opened and closed with the keyboard, and the project switcher driven by the arrow keys, Enter and Escape;
- the sign-in form submitted empty, to check error identification and where focus lands.

### Results

| Criterion | Result |
| --- | --- |
| 1.3.1 Info and relationships | Pass. One `main` per screen, a labelled navigation for the rail and for breadcrumbs, headings in order, `<dialog>` for both modals. |
| 1.4.1 Use of colour | Pass. Every status carries a word as well as a tint (scan stages, coverage states, project lifecycle, badges). |
| 1.4.3 Contrast (text) | Pass after fixes. Dark: foreground 14.47:1 at worst, muted 7.38:1, subtle 4.63:1, accent 6.50:1, status on its tint 6.89:1 at worst. Light: foreground 16.44:1, muted 6.64:1, subtle 5.05:1, accent 5.20:1, status 5.30:1 at worst. |
| 1.4.4 Resize text | Pass. At 200% (640 CSS px of a 1280 px viewport) no screen loses content or scrolls sideways. A text-only 200% pass also kept every value readable. |
| 1.4.10 Reflow | Pass after a fix. No horizontal scroll on any of the six screens at 640px or 320px. |
| 1.4.11 Non-text contrast | Pass after a fix. Control borders are 3.42:1 (light) and 3.12:1 (dark) against their surface; the focus ring is the accent, 5.20:1 or better. |
| 1.4.12 Text spacing | Pass. With line-height 1.5, letter-spacing 0.12em, word-spacing 0.16em and paragraph spacing 2em injected, nothing clipped and nothing scrolled sideways. |
| 2.1.1 Keyboard | Pass. Every control on all six screens is reachable and operable with Tab, Enter, Space, the arrow keys and Escape. |
| 2.1.2 No keyboard trap | Pass. Escape closes the drawer and the switcher, and focus returns to the control that opened it. |
| 2.4.1 Bypass blocks | Pass. The skip link is the first stop on every screen and moves focus to `#main`. |
| 2.4.3 Focus order | Pass. Sidebar, then top bar, then the page's own controls, then the create panel; no surprises and no off-screen stops. |
| 2.4.7 Focus visible | Pass. A 2px solid outline on every focused control, including the card links, which draw it on the card through `::after`. |
| 2.4.11 Focus not obscured | Pass. No focused element was covered by the sticky header at any scroll position tested. |
| 2.5.8 Target size | Pass. Breadcrumbs and the sign-in switches were 16px tall text lines and now carry a 24px hit area. A project card's name link is a 16px line, but the card itself is the target (clicking its lower corner navigates), which is the documented inline exception. |
| 3.3.1 Error identification | Pass. Submitting the sign-in form empty marks both fields `aria-invalid`, prints each message in a `role="alert"`, and moves focus to the first invalid field. |
| 3.3.2 Labels or instructions | Pass. Every input has a `<label for>`, `autocomplete` set, and a hint linked with `aria-describedby` where a rule applies. |
| 4.1.2 Name, role, value | Pass after a fix. No control is left without an accessible name; the switcher now declares `role="combobox"`, `aria-expanded` and `aria-autocomplete="list"` so the option the arrow keys move is announced. |
| 4.1.3 Status messages | Pass. Loading, polling and scan-state changes use `role="status"`; errors use `role="alert"`. |

### What the pass found

1. **Light-mode subtle text at 4.22:1** on a raised surface, and **the success badge at 4.37:1** on its tint. Both sat under the 4.5:1 floor for small text. Fixed by darkening `--color-fg-subtle` and `--color-ok` in the light palette only; dark mode was already 4.63:1 or better.
2. **Form control borders at 1.3:1.** A control's boundary has to be identifiable at 3:1, and the shared hairline border was not. Fixed with `--color-border-control`, used by `Input`.
3. **The report screen scrolled sideways at 320px** by 31px: the evidence locator is JSON and had no break opportunity. Fixed by letting it wrap.
4. **Breadcrumb links and the sign-in switches were 16px tall.** Fixed with a 24px hit area.
5. **The project switcher had no combobox role.** The arrow keys moved a visual highlight that a screen reader could not follow. Fixed, and covered by `frontend/src/app/navigation/palette.test.tsx`, which is where the switcher's test lives now that the switcher is the command palette.

### Screens added after this audit (5 December 2026)

The pass below was made from the accessibility tree, the computed classes and the browser journeys, screen by screen, on
the screens this branch adds. It is a code-and-tree pass, not a screen reader session; the limits at the end of this page
apply to it unchanged.

| Screen | What was checked | Result |
| --- | --- | --- |
| Password reset (`/reset/confirm`) | Both fields have a `<label for>`; the refusal prints in a `role="alert"`; the success heading takes focus; no horizontal scroll at 320px. | Pass. |
| Landing page (`/`) | One `h1`, sections in reading order, skip link first, links carry a 24px hit area, nothing animates, so there is no motion to reduce. | Pass. |
| Findings list | The validation filter is a native `<select>` with its own label; loading is `role="status"` and errors `role="alert"`; the filter says it covers the rows loaded so far, so the count is not read as the review's total. | Pass. |
| Finding detail | Breadcrumb is a `nav` with an accessible name; the evidence block is a description list; a long locator wraps instead of scrolling the page at 320px. | Pass. |
| Evidence explorer | Each row's open button is named for the evidence it opens; the panel that opens above the list takes focus when it opens and hands it back to the row when it closes; the paging button is disabled while a page is loading. | Pass after a fix. Opening a row used to leave focus below the panel that had just appeared. |
| Reviews list | State badges sit beside the message they describe rather than replacing it; each link is named for the review it belongs to (`Open review s1`), not for the word "Open"; the 320px reflow check covers it. | Pass. |
| Project sections | One `nav` named "Project sections" on every project screen, exactly one link marked `aria-current="page"`, keyboard order following the visual order. | Pass. |
| Rename dialog | A native `<dialog>`, so focus is contained, Escape closes it and focus returns to the Rename button; the field has its own label; an empty or long name is marked `aria-invalid` and explained in an alert; the heading that carries the new name takes focus on success. | Pass. |
| Delete and restore | The confirmation is a native `<dialog>` with the project's name in its heading; the restore window is explained in text, not only in the warning colour; each outcome is written into a `role="status"` that also takes focus. | Pass. |
| Inventory | The snapshot picker is a native `<select>` with its own label; the file list is a plain list, each row a path, a language badge and a parse state, so the state is text and not only colour; the two empty states are different sentences rather than one; a long path wraps instead of scrolling the page at 320px, and takes its own line there rather than being squeezed beside the badges. Two further lists appear only when the answer carries them: what the review left out (each path with its reason in words, and an unknown code shown as the code itself), and the checks and the files they cover, derived from the per-file check ids. Each file row names the checks it is eligible for, and a check id is not split mid-word at 320px; it breaks at its hyphen, because the line naming it sits outside the path's break-anywhere cell and `frontend/src/modules/assessments/coverage/coverage-files.test.tsx` asserts that structure, since no pixel test would be honest here. | Pass. |
| Asset exposure and criticality | Each select points at its own visible label, its target is at least 24px tall, "unknown" is an offered answer and the text says what each answer changes. | Pass after a fix. Both selects were previously named by an `aria-label` that repeated the visible label, which reads the same thing twice in some screen readers. |

Not re-measured: the new screens use the colour tokens the earlier pass fixed (subtle text and the success tint in light
mode, control borders), so the measurements above carry over rather than being taken again. No screen reader and no
automatic check were used, for the reasons given below.

### What this audit does not cover

- **No assistive-technology pass.** No NVDA, JAWS or VoiceOver session was run, so the reading order and announcements are judged from the accessibility tree, not from a screen reader's speech. That is the largest remaining gap.
- **No third-party audit.** WCAG 2.2 AA has evidence behind it, not certification.
- **No automatic accessibility check in the unit suite.** The unit-suite axe check was removed on 4 Dec 2026 by Ibrahim Hamdy's decision. `frontend/e2e/a11y.spec.ts` runs axe-core 4.14.1 over 12 screens in both themes and fails on a serious or critical violation; the scan and report screens are covered by this manual pass as well.
- **Empty, loading and error states** were exercised where the demo data produced them, not each one systematically.
- **No cognitive or reading-level review**, and no test with browser zoom on a physical mobile device.

### Repeating it

Run the app (`npm run dev` in `frontend` against the API or the demo API), then walk the six screens at 1440px, 640px and 320px in both colour schemes, checking the measurements listed under "How it was measured". The contrast numbers come from the computed styles, so a token change shows up immediately; the checks are cheap to repeat after any visual change and belong in the same pull request as that change.
