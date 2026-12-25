# Architecture

How the system is built and how its parts fit: the backend layout and what each module owns, and the agent layer that
reads what the deterministic pipeline finds. This page is what is true of the code; what the product is meant to become
is the [Blueprint](blueprint/README.md), what is still missing is [gaps.md](gaps.md), and why something is the way it is
is an [ADR](adr/README.md).

It folds the two pages that described the layout from different ends: the structure proposal, with what has landed marked
in each row, and the agents and orchestration summary.

## The backend structure: the proposal, and what has landed

This page began as a proposal written before the work, and most of what it proposed has since landed. Each row below
says which state it is in, in bold, so the table is the record of why the layout is what it is rather than a plan of
what is still to come; section 4 lists what is actually left. It is kept as it was written, one heading level down,
because the reasoning per move is what makes a later change to the same module arguable.

<!-- docs-paths: historical -->
<!-- The four directory names and `engine` in the paragraph below are where the modules were; the current folder is `catalog/`. -->
The engine move changes one thing this proposal assumed: the detection knowledge moves out of `capabilities/`, `rules/`,
`tool-definitions/` and `knowledge/` into one `engine` folder at the top of the tree, so the paths in the rows below that name those four are
where the modules were, not where they are going. What the tree holds now is `catalog/`: one folder per check, with
`tools/`, `weaknesses/`, `advisories/` and the vocabulary files beside them, and the loader reads that folder and nothing
else.

### 1. Target backend layout

| Move | Why | Cost and order |
| --- | --- | --- |
| Business logic out of `api/routes/*.py` into `modules/<feature>/service.py`; the route module keeps only the request, the principal and the response — **scans, projects, auth, assets, uploads and the findings reads done**: `api/routes/scans.py` keeps the request, the principal, the idempotency key and the response model, and `modules/reviews/service.py` owns creation, paging, status, evidence, cancel and the report body; `api/routes/projects.py` keeps the same, and `modules/projects/service.py` owns create, page, rename, delete and restore, including the three writes a delete makes; `api/routes/auth.py` keeps the Origin check, the rate limit, the cookie and the response codes, and `modules/identity/service.py` owns registration, sign-in with its failure counting and lockout, reset issuance and reset confirmation; `api/routes/uploads.py` keeps the same, and `modules/ingestion/service.py` owns the intent, the stored bytes and finalize while `modules/assets/service.py` owns what an upload is attached to; `api/routes/model_connections.py` keeps the request for the findings list, one finding and the evidence page, and `modules/findings/service.py` reads them, leaving model connections, the override and the export in that module for now; the other route modules follow one per PR | Blueprint 02: "API routes delegate to services; workers call the same application interfaces." Today `api/routes/scans.py` writes `run_manifests`, `stage_runs` and `jobs` itself, while `backend/src/tracex/engine/run.py` updates the same `stage_runs` rows: two owners of one table, one in the API and one in the worker. | Mechanical but touches every test that calls a route. One feature per PR, starting with scans (the biggest offender). |
| The finding lifecycle SQL out of `backend/src/tracex/engine/run.py` into `modules/findings/service.py` (findings, occurrences, evidence links, candidates, validation decisions, risk assessments) — **all three groups done**: findings, occurrences and their evidence links, then candidates with their evidence roles and validation decision, then the risk assessment of each occurrence, all live in `modules/findings/service.py`; coverage stays in the pipeline, because it is about what was looked at rather than about a finding | One function currently owns stage transitions, observations, evidence, findings, candidates, validation, risk and coverage. A change to finding semantics has to be reasoned about inside it, and no other caller (report, purge, a future remediation stage) can reuse the rules. | Highest value, highest risk. One table group per PR: findings and occurrences first, then candidates and validation, then risk. |
| Stage vocabulary and transitions into `backend/src/tracex/modules/reviews/stages.py`, next to `STAGES` (first in `engine/state.py`, moved to the feature module in phase 4 so that `modules/reviews` no longer imports the driver) — **done**: the module owns the vocabulary and every stage-row write (`queue`, `ensure`, `move`, `cancel_open`, `fail_open`, `fail_and_skip`, `rows`), the API reaches it through `modules/reviews/service.py` and the worker through the pipeline, and the lease path that used to write the rows itself now reports an exhausted job and lets the pipeline close it; `tests/test_stage_writers.py` fails if any other file names a write against `stage_runs` | Stage state is written in three places today (section 2a). | Small; do it first, because the two moves above both touch stage rows. |
| HTTP status out of `core/errors.py` — **done** | Blueprint 02: "Domain logic MUST NOT import HTTP". `ApiError` and its subclasses carried `status_code`, and four module files imported them, so module code already depended on a transport detail. Now `DomainError` in `core/errors.py` carries only the code and `retryable`, and `api/errors.py` maps each code to a status. | Landed in the errors-levels change; raise sites kept their names, so the diff was the base class, the handler and the imports. |
| Pydantic response models for the routes that return a plain dict — **most operations name one**: scans, projects, uploads, findings, evidence, the override, the model connections, and the report body, which names `TracexReport`. The rest are the operations with no JSON body to type (the `204` answers, the two GitHub redirects, the PDF and a tool run's output) and the few that declare an inline schema rather than a named one (registration, the password-reset request, the two health probes, the JSON export). The split, with its counts and the operation-by-operation list, is generated from `contracts/openapi/tracex.openapi.json` in [tree-facts.md](tree-facts.md) rather than restated here. | An operation with no named model has a schema the generated TypeScript types cannot describe, so the web client is typed by hand there. This is the root of the contract weakness, not a cosmetic issue. | One route group per PR. `contracts/` is the planned home, so this is also what makes that package exist for a reason. |
| Delete the empty packages (`api/routes/`, `contracts/`, `modules/evidence/`, `modules/reporting/`, `intelligence/orchestration/`) — **five of five, and the fifth's files moved rather than vanished**: `api/routes/`, `contracts/`, `modules/evidence/` and `modules/reporting/` are gone, and the files the Phase 1.4 branch put in `intelligence/orchestration/` are `agents/contracts.py`, `agents/lead.py` and `seam.py` at the package root, with the seam's builder in `bootstrap/model_seam.py`; its `units.py` was deleted in phase 4 (ADR-032 update), and git tracks no source file of the package | The dead-file report (#46) recommends it: blueprint 02 lists them and then says "This is a planned layout, not scaffolding. Create modules when first needed." | Decided by the user on 3 Dec 2026; the four that nothing imported went in one commit. |

Kept as they are, with the reason written down so a later pass does not reopen them:

- `modules/github_intake/` (the read-only GitHub client seam, its offline stub and the installation records) and `api/routes/github.py`.
- `agents/models/` (gateway, providers, budget, outage) and `modules/model_connections/` (connection storage and
  verification) are two homes for model code, but they are two different jobs: the model layer and the module that owns
  a customer's connection. The boundary belongs in a docstring in each, not in a move.
- `core/pagination.py` carries cursor encoding, which is transport-shaped, but both the API and the report use it and
  it has no HTTP dependency. Leave it.
- The `modules/` names already match the blueprint's module list; no renaming.

### 2. Structural findings that will cost the project later

**a. Stage state lived in three places — resolved.** `backend/src/tracex/modules/reviews/stages.py` owns `STAGES`, the reason-code
vocabulary and every stage-row write now, the API reaches it through `modules/reviews/service.py` and the worker through
the pipeline, and `backend/tests/test_stage_writers.py` fails if any other file names a write against `stage_runs`; the
row in section 1 records the same move. The finding, as it was written before that:

`modules/reviews/status.py` held `STAGES` and the reason-code vocabulary;
`api/routes/scans.py` created the stage rows at scan creation, cancelled them, and read them for the status view;
`backend/src/tracex/engine/run.py` moved them through their states and cancelled them from the worker. The cost is not the
duplication itself, it is that the two writers use raw SQL against one table with no shared definition: adding a stage,
changing what an attempt means, or making a cancel idempotent means editing the API and the worker together, and a
disagreement shows up as a run that looks queued while nothing runs it. One module owning the vocabulary and the
transitions, called from both sides, removes that class of bug.

**b. The finding lifecycle's SQL has moved out of the pipeline.** `_publish` used to insert observations, evidence,
candidates, validation decisions, findings, occurrences, evidence links, risk assessments and coverage records itself,
which is why the two performance fixes in this queue (#40, #44) both landed inside that function. The finding tables'
writes now live in `modules/findings/service.py` (see row 2 above: findings, occurrences and their evidence links, then
candidates with their evidence roles and validation decision, then the risk assessment of each occurrence), so a rule
about findings is implemented in one place rather than in the pipeline and in the report's own read path. Coverage stays
in the pipeline, because it is about what was looked at rather than about a finding, and the observation and evidence
writes stay with it.

**c. The generated contract files are committed, and CI checks them.** `contracts/openapi/tracex.openapi.json` is
checked in CI by `backend/scripts/export_openapi.py --check`, and `frontend/src/generated/schema.d.ts` by
`npm run check:types`. Both stay committed (decided 3 Dec 2026): a checkout typechecks and a reviewer sees the contract
change in the diff without running the generator first, and CI fails when a committed file no longer matches the app.
The cost is that every pull request touching the API regenerates both and conflicts with every other such pull request,
so the rule is to regenerate them in the same commit and never resolve a conflict in them by hand; it is in
[contributing-notes.md](foundation/contributing-notes.md).

**d. Most routes have a response model now, and the rest are named.** An operation names a model when it returns JSON the generated client is typed against. The ones that do not are the `204` answers, which have no body; the two GitHub redirects, which answer `302`; the PDF and a tool run's output, which answer with something other than JSON; and the few that declare an inline schema rather than a named one: registration, the password-reset request, the two health probes and the JSON export. The counts, and the list of those operations, are generated in [tree-facts.md](tree-facts.md). The report body is not among them. `GET /v1/projects/{project_id}/scans/{scan_id}/report` names `TracexReport`, and the web types the body from the generated schema in `frontend/src/modules/assessments/reports/api.ts`, not by hand in the client. Everything the web generates from the contract is only as good as the models behind it, and the inline schemas are the ones that still tell a client nothing.

**e. Not a problem: the job queue scales.** `leases.claim_next` selects with `FOR UPDATE SKIP LOCKED` and re-checks the
lease generation before publishing, so workers can be added horizontally without a lock or a leader. The attempt cap
added in #35 closes the poisoned-job loop. This part is ready for load.

### 3. What a realistic load test would look like

The harness is in [`loadtest/`](../loadtest/README.md). This section is what it should prove on one instance and what
has to change before the numbers can hold; the harness has been run against a local API, not yet on a Docker host.

**The endpoints that matter, in order of expected load**

1. `GET /v1/projects/{id}/scans/{scan_id}` (status). The hottest endpoint by far: every open client polls it while a
   scan runs, so its cost multiplies by concurrency, not by scans.
2. `PUT /v1/projects/{id}/upload-intents/{intent_id}/content`. Streaming upload, bounded by `zip_max_compressed_bytes`
   (50 MiB) and by the spool's memory bound (#37).
3. `POST /v1/projects/{id}/scans`. Idempotency key, an advisory lock, a quota count, and the manifest, stage and job
   inserts: the heaviest write path per request.
4. `GET .../scans/{scan_id}/report` and `GET .../scans/{scan_id}/findings`. The report reads the stored payload and
   checks its digest; the findings list runs one evidence query per occurrence on the page.
5. `POST /v1/auth/login`. Rate limited per client, and the place where a bucket bug is a security bug (#39).

**A single-instance target worth defending**

One API instance (4 vCPU, 8 GB) with one uvicorn worker, one worker process, and Postgres with 4 vCPU:

- 50 status polls per second at p95 under 150 ms, sustained for 10 minutes, with the API's resident memory flat.
- 5 concurrent uploads of 10 MiB per second, API RSS staying within a few hundred MiB (the spool bound, not the archive
  size).
- 2 scan creations per second, no deadlocks, idempotent replays returning the same scan.
- 20 report reads per second at p95 under 300 ms.
- Error rate under 0.1 percent, and no request over 2 s.

The status poll dominates because it is the one endpoint whose load is set by users rather than by scans. These numbers
are a starting point to argue with; the useful output is the shape of the curve and the first resource to saturate.

**What has to change before those numbers can hold**

1. The status endpoint reads the coverage rows, not the report body. The route asks `coverage_records` for the
   run's rows and builds coverage from them; it reads and parses the stored body only when a run has no coverage rows,
   which is the case for a report published before those rows were written. The poll's own cost is measured in
   [the status poll's cost](operations.md): 6 statements per poll at every size when measured, 8 now that the route also
   reads agents and activity (still flat across sizes, under the cap of 10). The body's parse cost, 0.07 ms at 24 KB,
   1.02 ms at 346 KB and 4.08 ms at 1.38 MB, is paid only on that fallback, so a large report does not tax every poll;
   if the fallback ever matters, `reports` gains a `coverage` column written beside the digest and it disappears.
2. The connection pool is stated once, in `infrastructure/database/session.py:make_engine`: 5 held, 10 more allowed,
   5 seconds to wait, and the API, the worker and the purge all build their engine with it. Before that the three
   entrypoints took SQLAlchemy's defaults (15 per process, a 30-second wait) and `make_engine` was a helper nothing
   called. A request that cannot get a connection is answered `503 unavailable, retryable`. Postgres defaults to 100
   connections, 97 usable, so six saturated processes fit and seven do not; the arithmetic, the process cap and the
   alternative for when the count grows are in the connection-budget decision note.
3. The rate limiter and the idempotency records are already shared, so a second API process neither doubles a bucket
   nor replays a mutation: buckets are `rate_limit_buckets` spent with one atomic statement per check (migration 0006),
   and keys are `idempotency_records` under a transaction-scoped advisory lock. What they cost is measured in
   [the per-check budget](operations.md): one statement and 0.147 ms per check, and a second connection held while the
   request's own is open.
4. The findings list reads evidence per occurrence on the page; on a page of 200 findings that is 200 extra queries.
   Same fix as #40, applied to the list.
5. Finalize still expands the archive in memory under `zip_max_expanded_bytes` (recorded in `docs/gaps.md`), which caps
   concurrent finalizes per instance regardless of the upload path.

**How to run it.** The harness is in [`loadtest/`](../loadtest/README.md): k6 against `compose.yaml`, with the rates
above written into the scripts as thresholds. `seed.py` builds the 10 MiB and the 50 MiB archive, registers the account
and creates the project, the asset, one upload and one scan; `poll.js`, `mixed.js` and `upload.js` are the three
scenarios, each with a two-minute ramp, eight minutes of steady state and a one-minute drop. Run the same scenario once
with the worker idle and once with it running, so the API and the worker are measured separately: a Semgrep run is
CPU-bound and would otherwise be read as API latency. The README records what the harness has and has not been run
against, and how the rate limiter answers when a scenario's rate is above a bucket's sustained rate.

### 4. Order of work

The four moves this list used to carry are done, and section 1 records each of them: the stage module
(finding 2a), the errors split, the response models, and the findings service. What is left:

1. Run the load test against whatever the budget settles at. The harness is in [`loadtest/`](../loadtest/README.md)
   and the status poll's own cost is measured ([the status poll's cost](operations.md)); the run is what
   turns it into a latency number.

## Agents and orchestration

The code-based Analysis Lead routes deterministic observations to bounded specialists; AGT-001 source/configuration, AGT-002 dependency, AGT-003 conditional reviewer, and AGT-004 policy reviewer for a declared policy or a declared link (`backend/src/tracex/agents/profiles/policy_reviewer/`, `agents/lead.py` `DECLARED_KINDS`, `docs/records/p63-policy-specialist.md`). Context is scoped and redacted; code sharing is opt-in. Which languages a model request may contain is data: the `model_visible` flag on each language in the engine folder's `languages.json`, read by `agents/models/scope.py`, javascript and typescript today, with the module's own set kept as the answer for a file that does not carry the flag yet and for a tree that does not carry the file at all, and a file that is present and wrong stopping the service rather than being read past. The scanner side of the same file records `analysed`, which decides the extension-to-language map of the inventory and which languages the planner analyses as source, so a language is added to the vocabulary and not to two modules. The worker uses a pinned model connection and shared review budget. The reviewer cannot turn unsupported model assertions into confirmed evidence. See [ADR-031](adr/031-specialists-lead-validation-reviewer.md), [ADR-037](adr/037-model-connection-selection-and-the-review-seam.md), [activity](foundation/review-activity.md) and [gateway](foundation/model-gateway.md).

Functional checks: route source and dependency tasks based on applicability; skip inapplicable tasks explicitly; persist observations and handoffs; validate structured responses; recover after failure without duplicate writes; combine valid findings in one report. The recorded real-model run did not exercise all three successfully. A future API specialist is design work, not a current capability.
