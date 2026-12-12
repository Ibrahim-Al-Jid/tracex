# TraceX — Product

**Design baseline.** Owns what TraceX is, who uses it, what it refuses to claim, and the requirement register.
[Index](README.md).

## What TraceX is

TraceX is an evidence-first security review tool for source code. A person gives it a project, it runs registered
analysers over a pinned copy of that project inside a sandbox, and every finding it publishes points at evidence - a
file, a line and a digest - and at a coverage record that says what was checked, what was not, and why.

It is built for one person reviewing their own code and wanting a report they can act on and defend, instead of a list
of alerts. It is a review, not a certificate: a clean report means the registered checks found nothing in what they
read, and the report says what they did not read.

## Who uses it

There are two people in the design, and they are not roles on a project.

- **The actor.** One person, their own projects. They upload or connect a project, start a review, read the findings,
  decide what to fix, and keep or share the report. Nobody else can see a project they do not own, and there is no
  membership model, no invitation and no second person on a project.
- **The operator.** The platform side: whoever runs the deployment, the database and the object store. The operator is
  above the product, not inside a customer's project, and has no route in the application that returns a project's
  source, files or raw tool output. [Platform security](06-platform-security.md) owns that boundary, including what it
  does not cover.

## What a review does

| Step | Design |
|---|---|
| Source | A ZIP upload or a GitHub App installation gives the project a source version. The version is pinned by digest, and a review reads that version, not whatever the branch holds later. |
| Inventory | The review reads the pinned source into files, packages and routes, records what it could not parse, and plans from that inventory and the registry. |
| Plan | Each check that applies is planned against the files it applies to. A check that cannot apply is recorded as coverage, never as a clean result. |
| Run | Each applicable tool runs inside the analyzer sandbox, with no network, against the tool version and the rules its check record names. |
| Evidence | A candidate becomes a finding only with a locator that resolves in the snapshot it was found in. Validation records what supports the claim and what contradicts it. |
| Coverage | The run publishes what executed, what was excluded, what failed and why. A partial run says so. |
| Report | The saved report body carries the findings, the evidence and the limitations. It is served as JSON, as a PDF, and in phase 3 as SARIF. |

## Inputs

| Input | Phase | Design |
|---|---|---|
| ZIP | 1 | Uploaded into an owned project, validated against the archive limits, and finalized into an immutable artifact version pinned by digest. Path traversal, symlinks, special entries and excessive compression are rejected. |
| GitHub | 1 | A GitHub App with read access to a selected repository resolves a ref to a commit and fetches that revision with a scoped installation token. The commit is recorded on the report. The intake produces the same normalized source as a ZIP. |
| URL asset | 3 | A URL registers an asset and nothing more. No request is made to it. |
| OpenAPI contract | 3 | A contract is stored as a versioned artifact and read with local references only; remote references are disabled. |
| Imported observation | 3 | A sanitized, attributed record - source, capture date, environment - is stored as evidence about a deployment, not as something TraceX observed. |

## Outputs

The report is one immutable stored body per review, and everything else renders from it: the JSON export, the PDF and,
in phase 3, the SARIF export. The app shows the body with per-check coverage, run history and the change since the
previous review; the PDF is the short form and prints the findings and the limitations without a coverage table.

The PDF and the SARIF are rendered from the stored body, never from live rows, so two exports of one review cannot
disagree about that review. The file name of the PDF is stamped at publish and frozen.

## What TraceX refuses to claim

- It does not certify an application as secure, and a zero-finding report is not proof of anything except that the
  registered checks found nothing in what they read.
- It does not execute uploaded code, and it does not run the customer's build.
- It does not make live requests to a customer's system. A URL is an asset, not a target. Live review is phase 5, it is
  deferred until a customer asks for it and signs a target grant, and until then the boundary holds.
- It does not claim a language or a framework it has no check for. A language is analysed where a check covers it; the
  rest is inventoried and its packaging is still read.
- It does not publish a check as supported coverage because a rule exists. A check reaches `supported` only with its
  fixtures and a recorded scan ([detection](04-detection.md)).
- It does not infer exploitability from an advisory match, and it does not invent a severity it cannot compute.

## The five phases

| Phase | Design in one line |
|---|---|
| 1 | The review product: accounts, projects, sources, the review as the customer sees it, findings with evidence and risk, the report and its exports. |
| 2 | The engine: the catalogue, the tools and the sandbox, evidence adjudication, coverage, the model layer and the three specialists. |
| 3 | Evidence beyond the source tree: API assets, contracts, imported observations, policies and verified links; the engine's proof work; SARIF. |
| 4 | The finding lifecycle and action: comparison, Ask TraceX, patch preview, an approved GitHub draft PR, the comparable recheck. |
| 5 | Live targets (deferred), schedules, the operator's break-glass, and the deployment: dedicated analyzer host, restore drill, production object store. |

[Delivery](07-delivery.md) owns the work items and what done means for each phase.

## Requirement register

Each requirement belongs to one phase. "Acceptance" is what has to be true for it to count, including the negative case.

| ID | Phase | Requirement | Acceptance |
|---|---|---|---|
| REQ-001 | 1 | English landing, sign-in and sign-out, a private project sidebar and a mobile drawer | a second account is denied; keyboard navigation and reduced motion work |
| REQ-002 | 1 | Create, list, rename and delete an owned project, with a restore window before purge | foreign ids are denied; deletion follows retention |
| REQ-003 | 1 | Upload a ZIP, finalize immutable bytes, read the inventory | a reused upload URL cannot change the accepted snapshot; a malformed archive is rejected |
| REQ-004 | 1 | Read-only GitHub installation and a pinned ref | a revoked installation fails; ZIP and GitHub produce the same snapshot interface |
| REQ-005 | 1 | A verified BYOK model connection and a model choice on the review | an invalid key or an unsupported model is rejected; the key is never returned |
| REQ-006 | 1 | Per-scope routing to the checks that apply | an unsupported input shows its limitation instead of a clean result |
| REQ-007 | 1 | A durable asynchronous review with status, activity and cancellation | reload, retry and a stale lease are covered |
| REQ-008 | 1 | Tools, specialists, evidence validation and a static fallback | a hallucinated locator is rejected; a provider failure keeps the valid results |
| REQ-009 | 1 | Unified findings with severity, confidence, priority and coverage | a locator is present on every finding; an unknown severity is not invented |
| REQ-010 | 1 | JSON export, cursor pagination, and a private evidence explorer | the export is the saved report; a foreign export is denied |
| REQ-011 | 3 | A URL asset, an OpenAPI contract and a sanitized imported observation | a URL alone is insufficient; remote references are blocked; a stale observation is labelled |
| REQ-012 | 3 | An internal policy, link verification and mixed scopes | an incompatible deployment stays a separate scope |
| REQ-013 | 4 | Ask TraceX answers about a selected report | it cites current evidence or abstains; it never writes |
| REQ-014 | 1 | Finding dispositions with a reason, and a PDF export | the disposition is append-only and audited; the PDF and the JSON export agree |
| REQ-016 | 4 | A supported patch preview, an approved copy and a recheck | an exact base and diff are required; the original is unchanged |
| REQ-017 | 4 | An approved GitHub draft PR and its verification | revoke, stale base and retries are handled; merged and verified are distinguished |
| REQ-018 | 5 | A separately authorized, bounded live review | an unauthorized, expired or out-of-scope target is denied; there are no arbitrary tool calls |
| REQ-019 | 5 | A scheduled review | authorization is rechecked at the trigger; revocation stops future work |
| REQ-021 | 5 | Vetted coverage, provider and tool expansion | compatible adapters, licences, evidence predicates and functional fixtures |
| REQ-022 | all | Security, privacy, audit and retention | the negative isolation and security suite passes; deletion is evidenced |
| REQ-023 | all | Durable implementation and review activity tracking | pinned manifests, truthful status and traceable task outcomes |
| REQ-024 | 1 | Code inventory: files, symbols, imports and route mapping | unresolved links stay unknown; uploaded code is never executed |
| REQ-025 | 1 | A capability registry and versioned knowledge | the planner excludes unsupported checks; the report uses the pinned registry |
| REQ-026 | 1 | A React SPA built on generated API types | build, route reload, session expiry and contract drift are tested |
| REQ-027 | 5 | Operational recovery and continuous monitoring | a restore drill, revoked schedules, bounded queues and rollback are tested |
| REQ-028 | 1 | No operator path to a project's source, files or raw tool output | a test proves an operator session cannot read them; the policy table decides every route |
| REQ-029 | 3 | A SARIF export of the saved report | the export renders the stored body and matches the JSON export for the same review |
| REQ-030 | 4 | Comparison of two compatible reviews | new, existing and no-longer-observed are labelled; incompatible coverage is explicit |
| REQ-031 | 2 | An advisory snapshot that is refreshed and dated | the refresh records its export date; a report names the snapshot it used |
| REQ-032 | 5 | A break-glass access the project owner can see | one named procedure writes who, when, why and which project; the owner reads it on their project |

Two requirements are withdrawn by the product owner and are not part of the design: notifications on review completion,
and team roles with invitations and a role matrix. The product has one actor per project, and a review is read where it
is made.

| ID | Requirement | Acceptance |
|---|---|---|
| NFR-001 | Private by default, least privilege, explicit retention | security suite and deletion audit |
| NFR-002 | Durable, cancellable asynchronous reviews | restart and stale-worker tests |
| NFR-003 | Bounded CPU, memory, time and model cost | budget and load fixtures |
| NFR-004 | Accessible English UI, responsive, keyboard, reduced motion | WCAG 2.2 AA target; manual and automated checks |
| NFR-005 | Reproducible deterministic checks; AI variation disclosed | pinned manifests and fixture repeatability |
| NFR-006 | Extensible adapters and backward-compatible contracts | adapter fixtures and migration tests |
| NFR-007 | No private data or secret leakage through reports, telemetry or providers | negative redaction and scope tests |
| NFR-008 | Documented operational recovery | tested recovery targets |

## Journeys

| Journey | Design |
|---|---|
| First visit | The landing page explains what is reviewed, what is not, and what it costs to run. Sign-in leads to the project list. A failed sign-in offers a retry, never a fake account. |
| ZIP review | Pick a project, upload a ZIP, see the inventory and the applicable checks, choose a model connection or none, start the review, watch it move through its stages, read the findings, the evidence and the coverage, then the report. |
| GitHub review | Connect the GitHub App, choose a repository and a ref, see the resolved commit before submitting, and get the same review as a ZIP of that commit. |
| Triage | Filter findings by severity, validation and priority; open a finding to see its locator, its evidence, how it was validated and what to do; record a disposition with a reason. |
| Share | Export the PDF or the JSON. The link opens the authorized project for the owner and nobody else. |

## Interface

- **Sidebar.** The TraceX mark, a way to start a new project, and the actor's projects. Opening a project reveals its
  overview, its reviews, its findings, its coverage and its settings. At narrow widths the same navigation opens in a
  drawer.
- **Review activity.** One panel on the running review, with the stages and the specialists that actually ran, each in
  a state that is persisted: queued, running, completed, skipped, failed or cancelled, with a safe reason. Internal
  routing labels, prompts and raw model output never reach it.
- **Findings.** Each finding card carries its evidence type and locator, the revision, severity, confidence, the
  validation state and the suggested resolution where one exists. A finding judged by the owner shows its disposition.
- **Settings.** The actor's own account: a display name and a username that can also be used to sign in, the model
  connections and the default review model, the code-sharing choice, and appearance. There is no team settings page,
  because there are no teams.
- **States.** Empty, loading, denied, partial, unsupported and failed states are designed for every data-driven page.
  No progress is fabricated, and no finding is simulated outside a labelled fixture.

## Boundaries

The detection scope is the catalogue, not a promise about languages: a check states the language, the framework and the
input it applies to, and the registry is the only list of what is supported. The vocabulary of languages, ecosystems
and file formats is data in the catalogue, so a language exists for the scanner or the model only because a file names
it. Which languages a model request may contain is a narrower question than which are analysed, and it is answered by
the same vocabulary.

Nothing in this chapter is a marketing claim. The advertised support is derived from the registry and published in
[security](../security.md), and a chapter never restates it.
