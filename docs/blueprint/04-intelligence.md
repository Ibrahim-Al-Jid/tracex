# TraceX — Hybrid intelligence

**Status:** technical design baseline; implementation status must be verified in the product repository. **Owner:** Hybrid intelligence. [Index](README.md).

## Responsibility and workflow
TraceX uses a controlled hybrid, not an unrestricted agent swarm. Deterministic code owns authorization, planning, resource accounting, tool invocation, evidence resolution, publication and risk calculation. AI supplies bounded contextual hypotheses, candidate analysis and explanations. The five workflow roles are Orchestrator (application code), Planning (deterministic), Analysis Lead (routing + specialists), Validation (rules with conditional reviewer), and Reporting (application code). They are not five autonomous agents. Contracts are defined in [data](03-data-and-contracts.md); publication predicates in [analysis](05-security-analysis.md).

## Planning and capability registry
The planner receives authorized scopes, inventory, current phase and pinned registry. It selects applicable checks using input type, language/framework/version, prerequisites, evidence availability and budget. It emits a DAG with stable task IDs and required/optional flags; missing prerequisite becomes explicit coverage, not a clean result. Tool tasks may run concurrently; specialist tasks consuming their observations depend on completion. Failed required work yields partial/failed outcome per architecture. Registry records `capability_id`, weakness IDs, input types, language/framework ranges, check IDs, tool/agent IDs, evidence predicates, version, phase, support state, tests and known limits. A check's record is `check.json` in its own folder under `engine/checks/<check id>/`, and the folder is its manifest: the rule files and any config file beside them that the record lists by digest are the files the folder holds, read and digested as one set, so a config that changes what a tool reports cannot be loaded without being digested or digested without being loaded; its fixtures resolve relative to the folder, and the folder name is the check id, so a record and its folder cannot disagree. There is one layout: the loader reads `engine/` and nothing else, so a check the engine does not hold is not a check. Generate coverage views from the registry, and generate the page rather than maintaining it: `scripts/generate_coverage_matrix.py` writes the coverage matrix from the same loader the pipeline uses, and CI fails when the committed page and the registry disagree, so there is no second hand-edited support matrix to keep in step. Validate references and licenses at build time.

## Agents
| ID | Specialist | Activation and output | phase |
|---|---|---|---|
| AGT-001 | Source & configuration | supported source scope; bounded contextual candidates and evidence IDs | Phase 1 |
| AGT-002 | Dependency | only when advisory/context interpretation adds value; no invented reachability | Phase 1 |
| AGT-003 | Validation reviewer | unresolved candidate with sufficient permitted context; predicate rationale or abstention | Phase 1 |
| AGT-004 | API contract/evidence | analyze declaration and imported behavior separately; when applicable and implemented | Phase 2 |
| AGT-005 | Authorization/context | verified links and policy context; conditional business-logic/correlation review | Phase 3 |
| AGT-006 | Ask TraceX | selected report read-only; cite permitted records or abstain | Phase 3 |
| AGT-007 | Remediation | allowlisted supported findings; proposal only, no direct write | Phase 4 |
Each profile under `intelligence/agents/<profile>/` defines objective, versioned prompt, input/output schemas, allowed retrieval capabilities, scope, context/token limits, activation, stopping, fallback and functional test cases. Do not create one agent per CWE. Source and dependency specialists can run independently; reviewer sees only candidate and relevant evidence, not unbounded conversations. Handoffs use CTR-022 via orchestrator, never direct unvalidated peer instructions. A failed or malformed output receives at most bounded retry; otherwise abstain and preserve deterministic observations. Agent responsibilities must be distinct; consolidate overlapping responsibilities and verify handoffs with integration tests.

Tool ownership is the profiles' `owns_tools`, not a table in this document: AGT-001 owns `semgrep` and `internal-checks`, AGT-002 owns `osv-scanner`, and AGT-003 owns none, because the reviewer reads candidates rather than tool output. Gitleaks and Trivy are owned by no agent, and that is policy rather than an omission. Gitleaks is deterministic-only: a secret finding is reported by its rule id, its locator and an excerpt read from the snapshot with the secret shapes replaced before the window is cut, a line that held nothing but the secret becomes `REDACTED` with a `masked_lines` count beside it, and a block whose masking cannot be verified is withheld with `redaction_unverified` rather than shown; no model is asked to interpret a secret finding, because the neighbourhood of a secret is the one thing the redaction policy exists to keep out of a provider request. Trivy is deterministic-only as well: its findings are failing misconfiguration checks, reported by check id, file and the lines the check read, which the deterministic path states exactly and a model could only restate. An observation from a tool with no owning specialist is neither dropped nor described as model-reviewed: `lead.plan_tasks` assigns only observations whose capability's tool has a specialist owner, so a Gitleaks or Trivy observation reaches the report through the deterministic path and no agent row claims it. The two rules are easy to run together and are not the same rule: an observation for a check that no capability ships is dropped before publication, when only observations matching a shipped capability are kept (`checkpoints.publishable_observations`), and the run keeps one note per tool naming how many there were and their check ids, so nothing about them is reviewed, while an observation from a tool with no owning specialist is kept, assigned to no agent, and reported through the deterministic path. Giving either tool an agent is a change to this policy with a privacy review, not a new profile.

## Tool registry and execution
| ID | Candidate tool | Purpose / phase |
|---|---|---|
| TOOL-001 | Semgrep CE | Phase 1 static rules; do not assume whole-program analysis |
| TOOL-002 | OSV-Scanner | Phase 1 resolved dependency/advisory matching |
| TOOL-003 | Internal reviewed checks | Phase 1 configuration |
| TOOL-004 | Gitleaks | Phase 1 candidate secret detection, subject to redaction/license tests |
| TOOL-005 | OpenAPI parser / Spectral candidate | Phase 2 local contract parsing and rules |
| TOOL-006 | Tree-sitter / TypeScript compiler API candidate | Phase 1 bounded code index |
| TOOL-007 | OWASP ZAP candidate | Phase 5 authorized dynamic runner only |
| TOOL-008 | CodeQL / Opengrep candidates | optional compatible static alternatives; license review |
| TOOL-009 | Trivy / Checkov candidates | optional compatible supply-chain/config expansion |
Tool definition files in `engine/tools/` own ID, version/digest, license, capabilities, accepted inputs, approved configurations, output schema, resource limits, network profile and status. The adapter code runs inside the analyzer runtime (`analyzer-runtime/checks/` and `analyzer-runtime/runner/`), which is the boundary that keeps it off the worker's network and credentials; `intelligence/tools/` holds the registry, the dispatcher and applicability. The pinned tool versions are installed into the worker image and bound read-only into the sandbox, so a tool is the version the definition names rather than whatever the host has. A tool request is validated against the registry, current authorization and budget; execution uses an allowlisted adapter, not arbitrary shell or uploaded scanner config. Store restricted raw result and normalized observations separately. Tool error, timeout and parse error are explicit. OSV data is refreshed by a controlled fetch process and pinned for offline analysis; verify the chosen scanner version supports that mode or block the integration. Tools are proposed, not installed. Official references: https://semgrep.dev/ ; https://osv.dev/ ; https://github.com/gitleaks/gitleaks ; https://www.zaproxy.org/ ; https://docs.github.com/en/code-security/codeql-cli . Verify commercial and redistribution terms in foundation.

Ownership of these tools follows the profiles' `owns_tools`, as ## Agents records it: Semgrep and the internal checks belong to AGT-001, OSV-Scanner to AGT-002, and Gitleaks and Trivy to no agent, so their observations are reported deterministically and no agent row claims them.

## Code intelligence
`modules/code_intelligence/` contains parsers, indexing, symbols, graphs, frameworks and retrieval. Build inventory from immutable snapshot: normalized path, digest, language, size, parse state, generated/excluded reason; parse JS/TS without executing project code or build scripts. Index symbol spans and import edges; extract supported Express route and middleware relationships using reviewed patterns. Unresolved dynamic imports, computed routes, alias or parser failures remain unknown. Never equate syntactic edges with proven runtime reachability. Index stores snapshot-scoped files/symbols/typed edges and source locators. Retrieval starts with check/evidence IDs, expands bounded related symbols/imports/routes within same snapshot and scope, ranks deterministically, applies size and redaction limits, and returns cited excerpts plus omissions. No vector database required; semantic retrieval may be added when required. Test parser errors, cross-file references, duplicate symbols, unresolved routes and scope denial. Phase 3 adds verified cross-artifact links, not arbitrary cross-project search.

## Model gateway and memory
`intelligence/models/` owns provider adapter, capability registry, redaction, usage, retry and budget enforcement. Start with one direct OpenAI-compatible integration selected after structured-output tests; provider expansion requires compatible adapters and security tests. Account BYOK stores secret reference only, validates connection and supported model, pins provider/model per run and records usage/cost when available. User selects model on New Review; connection management in Settings. No silent fallback to another provider or unexpected billing. Reject forbidden outbound context; minimize/redact before provider call. Static-only results remain available when AI fails, with partial coverage.

Which languages a model request may contain is data, not a constant in the scope module: the `model_visible` flag on a language in `engine/languages.json`, beside the extensions that language owns. In this tree the file records javascript, typescript and python as visible and json as not, and a language the file does not list does not exist for the scanner or the model. A missing or unreadable file stops the service instead of falling back to a list in Python, because a list in code is what the file replaced, so a broken vocabulary fails loudly rather than quietly restoring the older answer. The one state that keeps a built-in set is a file that records no `model_visible` flag at all, which is the vocabulary landing before the flag, and that set is javascript and typescript. A language that records no flag while other languages record one is refused rather than allowed, so the file cannot widen the scope by leaving a flag out. The same file answers the scanner's question separately: `analysed` says whether a language's files are planned into a scan at all, json records false and is inventoried and handed to the deterministic tools without being analysed as source, and a file with no `analysed` flag anywhere keeps the set that was analysed before the flag existed. That is where a language becomes visible to a model or stops being visible, and a language never becomes visible by accident. The ecosystems the dependency checks read are data on the same terms: the lockfile names, the format each one is parsed as and the directories the reader skips are entries in `engine/ecosystems.json`, so adding an ecosystem or a format is a record rather than a change in three modules; a tool definition separately names the lockfiles that tool will accept, which is the dispatcher's list and not the reader's. The tool cache keys on that file's digest beside the knowledge it already keys on, and a file that cannot be read produces no cache key at all, so an edit to the vocabulary is never answered from a run made under the old one.

Working context is ephemeral per task; run checkpoints support fenced recovery; project memory contains verified references and owner-approved facts only; history is the findings store; cache is deterministic and versioned; knowledge is a separate trusted catalog. Each persistent memory record carries project scope, provenance, trust state, artifact version, timestamps, expiry and access policy. Never persist uploaded instructions as system policy or replay stale grants. Retrieval rechecks current permission and evidence version. No cross-project semantic reuse. Prompt/profile versions and effective configuration are recorded in the manifest. Model output is schema-validated untrusted data. See [platform security](06-platform-security.md) for enforcement and [delivery](08-delivery.md) for numeric budgets.

## Detailed execution design
The orchestrator freezes a manifest before analysis; plans are validated for acyclicity, eligible scopes, available versions and aggregate limits. Each task is identified by run, scope, stage and capability. An attempt is separate from task identity. Claim uses an atomic database update; heartbeat renews a current lease; every write carries the fencing generation. After a crash, the new lease resumes from committed checkpoints only. Retry transient infrastructure failures within the original deadline; deterministic input errors are terminal. Cancellation invalidates future dispatch and prevents publication of a successful terminal report. Do not hold database transactions during model or analyzer calls.

| Transition | Trigger | Required effect |
|---|---|---|
| queued to preparing | valid lease | validate immutable inputs and current authority |
| preparing to running | inventory and plan frozen | persist planned tasks and exclusions |
| running to validating | required tasks disposed | retain valid observations; classify failures |
| validating to publishing | decisions and risk prepared | verify scope, lease and report consistency |
| publishing to completed/partial | atomic report commit | derive terminal state from applicable coverage |
| any nonterminal to failed/cancelled | unrecoverable failure or stop | stop dispatch, record reason and relinquish lease |

## Specialist profile specifications
All profiles consume CTR-022 and emit typed candidates or abstention. Common hard constraints: scoped read tools only, no write authority, no raw secrets, no cross-project access, no unlimited context expansion, no tool or model self-selection. The planner assigns a per-task share of the run budget; unused budget can be reassigned only by deterministic accounting. Stop on completion, insufficient evidence, deadline, cancellation or exhaustion. One schema-repair attempt is permitted within budget; otherwise return explicit failure. Provider retry policy is separate and bounded by the same deadline.

| Profile | Inputs and authorized retrieval | Output and acceptance | Activation and fallback |
|---|---|---|---|
| AGT-001 | assigned source/config observations; bounded source span, symbol and rule lookup | contextual candidate with claim, locator, evidence roles, limitations | eligible source task; preserve static observations if unavailable |
| AGT-002 | resolved inventory and matching advisory records; package and advisory lookup | interpretation of affected version and available context, no invented reachability | only when additional context question exists; deterministic advisory match remains |
| AGT-003 | candidate, family predicates and original evidence; scoped lookup | reasoned predicate assessment or abstention; cannot promote failed deterministic validation | selected unresolved/contradictory candidates; needs_review on uncertainty |
| AGT-004 | local contract pointers and separately attributed imported observations | declaration or observed condition with source-specific evidence | applicable Phase 2 contract context; deterministic parser/check output remains |
| AGT-005 | verified policy/resource/role links and source or observation context | scoped contradiction or invariant hypothesis with limitations | Phase 3 verified links only; independent analysis if linkage unresolved |
| AGT-006 | selected saved report, evidence and coverage; report-scoped search | answer with existing evidence IDs or explicit insufficient evidence | Phase 3 user question; separate budget; no autonomous follow-up |
| AGT-007 | supported finding, reviewed guidance and exact base reference | proposed scoped diff for human review; never applies it | Phase 4 eligible proposal; guidance-only if unsupported |

Each profile version includes prompt hash, model capability requirements, output schema version, allowed read functions, functional test cases and owner. Review prompt changes as code changes. System instruction, tool output and uploaded text remain distinguishable. No persistent prompt changes from model output. The conditional reviewer is not an independent security authority; its verdict is input to deterministic validation.

## Tool adapter and capability onboarding
| Step | Deliverable | Acceptance |
|---|---|---|
| Register | stable tool ID, exact engine and rule license, digest, input/output contract, scope, network profile | manifest references resolve; unsupported configuration rejected |
| Integrate | adapter, parser, normalizer, typed error mapping | valid/empty/malformed output and timeout fixtures |
| Isolate | approved image and bounded resource profile | host isolation test and no secret exposure |
| Map | capability, weakness, check and evidence predicate references | no unsupported language or family advertised |
| Verify | positive, clean, missing-context and failure fixtures | expected output, evidence validity and bounded execution |
| Enable | pinned version and integrated capability | explicit scope, functional tests and security controls |

A registry entry for each actual engine must use a distinct stable ID; grouped candidates in the baseline table are candidate families, not interchangeable runtime identities. Application analyzers run from the worker. Model-facing read functions are limited to exact evidence lookup, bounded source span, rule/weakness lookup and permitted symbol/context lookup. GitHub write integrations are neither analyzer tools nor model-facing tools. Normalizers preserve source provenance and reject malformed locator references. A tool returning zero observations is not evidence that all checks ran; coverage records remain mandatory.

### Capability definition example (design, not executable configuration)
```yaml
capability_id: CAP-COOKIE-SECURE-EXPRESS
weakness_ids: [WK-001]
input_kinds: [source_snapshot]
framework: express
check_ids: [CHECK-COOKIE-SECURE]
tool_ids: [TOOL-003]
optional_agent_ids: [AGT-001]
validation_policy: VAL-COOKIE-SECURE
phase: Phase 1
support_state: planned
```
Exact framework/version ranges, rule identifiers and fixtures must be pinned before enabling. Coverage is generated from capabilities plus run outcomes, not inferred from the number of catalog entries.

## Code indexing and retrieval lifecycle
1. Enumerate normalized paths and classify language/framework; retain excluded and unsupported records.
2. Parse eligible source without running project build scripts; record parser version and parse errors.
3. Index symbols with exact spans; map static imports and known Express routes/middleware using reviewed patterns; record unresolved edges separately.
4. Build task context from assigned observation IDs, exact evidence locators and bounded graph neighbors. Deduplicate spans, prefer directly relevant evidence, then expand within the remaining token budget.
5. Redact and verify scope immediately before model dispatch. Include omissions and unknown relations so the model can abstain. Persist IDs and hashes, not unrestricted prompt transcripts.
6. Invalidate derived indexes on snapshot/parser/config version change. Cache reuse requires current authorization and exact compatible manifest keys.

## Model connection and memory lifecycle
Connection states: pending_verification, ready, unavailable, revoked. Verification tests structured responses without sending customer code. A review pins connection reference, effective model identifier, profile and budget. On rate limit use bounded backoff; invalid credentials disable subsequent use and report safe error; provider outage preserves deterministic results. Record actual usage or unknown, never invent cost. Secret rotation must not silently move a running review to a different model or provider.

Memory reads resolve scope and version at use time. Working context is discarded on task termination; checkpoints are immutable attempt records; project context is owner-approved factual metadata, not executable instructions. History is retrieved from the canonical finding/report store. Cache entries include dependency versions and expiry; invalidation follows artifact deletion, policy changes or version changes. Revocation prevents further retrieval immediately. Retention and audit are governed by platform security. no semantic cache reuse across accounts.
