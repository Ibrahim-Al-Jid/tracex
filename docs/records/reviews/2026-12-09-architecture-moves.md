# The architecture proposal of 9 December 2026, and what landed (moved 2 January 2027)

<!-- docs-paths: historical -->

This was [docs/architecture.md](../../architecture.md) until 2 January 2027. The page had become two things at once: a
proposal written before the work, with each row annotated with what landed, and a load-test plan. The as-built page now
says what the tree holds; this record keeps the proposal and the reasoning per move as they were written, and the
load-test plan moved to [loadtest/README.md](../../../loadtest/README.md). Nothing below was rewritten.

## The page's own opening, as written

How the system is built and how its parts fit: the backend layout and what each module owns, and the agent layer that
reads what the deterministic pipeline finds. This page is what is true of the code; what the product is meant to become
is the [Blueprint](../../blueprint/README.md), what is still missing is [gaps.md](../../gaps.md), and why something is the way
it is an [ADR](../../adr/README.md).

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
| Pydantic response models for the routes that return a plain dict — **most operations name one**: scans, projects, uploads, findings, evidence, the override, the model connections, and the report body, which names `TracexReport`. The rest are the operations with no JSON body to type (the `204` answers, the two GitHub redirects, the PDF and a tool run's output) and the few that declare an inline schema rather than a named one (registration, the password-reset request, the two health probes, the JSON export). The split, with its counts and the operation-by-operation list, is generated from `contracts/openapi/tracex.openapi.json` in [tree-facts.md](../../tree-facts.md) rather than restated here. | An operation with no named model has a schema the generated TypeScript types cannot describe, so the web client is typed by hand there. This is the root of the contract weakness, not a cosmetic issue. | One route group per PR. `contracts/` is the planned home, so this is also what makes that package exist for a reason. |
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
[contributing-notes.md](../../foundation/contributing-notes.md).

**d. Most routes have a response model now, and the rest are named.** An operation names a model when it returns JSON the generated client is typed against. The ones that do not are the `204` answers, which have no body; the two GitHub redirects, which answer `302`; the PDF and a tool run's output, which answer with something other than JSON; and the few that declare an inline schema rather than a named one: registration, the password-reset request, the two health probes and the JSON export. The counts, and the list of those operations, are generated in [tree-facts.md](../../tree-facts.md). The report body is not among them. `GET /v1/projects/{project_id}/scans/{scan_id}/report` names `TracexReport`, and the web types the body from the generated schema in `frontend/src/modules/assessments/reports/api.ts`, not by hand in the client. Everything the web generates from the contract is only as good as the models behind it, and the inline schemas are the ones that still tell a client nothing.

**e. Not a problem: the job queue scales.** `leases.claim_next` selects with `FOR UPDATE SKIP LOCKED` and re-checks the
lease generation before publishing, so workers can be added horizontally without a lock or a leader. The attempt cap
added in #35 closes the poisoned-job loop. This part is ready for load.

### 4. Order of work

The four moves this list used to carry are done, and section 1 records each of them: the stage module
(finding 2a), the errors split, the response models, and the findings service. What is left:

1. Run the load test against whatever the budget settles at. The harness is in [`loadtest/`](../../../loadtest/README.md)
   and the status poll's own cost is measured ([the status poll's cost](../../operations.md)); the run is what
   turns it into a latency number.
