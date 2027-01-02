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

## The two dated passes

The B7 web regression checklist and the manual accessibility audit were both written on 4 December 2026, each with its
own branch, commits and run counts. They are records, so they are kept unchanged in
[records/2026-12-04-web-regression-b7.md](records/2026-12-04-web-regression-b7.md) and
[records/2026-12-04-accessibility-audit.md](records/2026-12-04-accessibility-audit.md), and this page keeps only what
still binds:

- **Scope.** Automatic accessibility checks stay out of the unit suite, by the owner's decision of 4 December 2026. The
  browser suite is where an automatic check lives: `frontend/e2e/a11y.spec.ts` runs axe-core over the signed-in screens in
  both colour schemes and fails on a serious or critical violation.
- **The manual audit's results.** Contrast was measured from the rendered page (worst case 4.63:1 for dark subtle text
  and 5.05:1 for light subtle text), control borders were at 3:1 or better, reflow held at 640 px and 320 px, and the
  keyboard walk kept focus visible and unobscured. The pass found five defects and all five were fixed in the same pull
  request.
- **What neither pass covers.** No screen-reader session has been run, no third-party audit exists, and empty, loading
  and error states are not each covered by an automatic check. NFR-004 has evidence behind it and is not certified.
