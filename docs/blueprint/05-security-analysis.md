# TraceX — Security analysis and vulnerability management

**Status:** technical design baseline; implementation status must be verified in the product repository. **Owner:** Security analysis and vulnerability management. [Index](README.md).

## Four authoritative stores
| Store | Content |
|---|---|
| `catalog/weaknesses/` | canonical weakness definitions, taxonomy and evidence requirements |
| `catalog/checks/<check id>/` | one folder per check: its `check.json` record, its rules and its positive and negative fixtures |
| `catalog/advisories/` | pinned published CVE/OSV metadata, aliases and exploit signals, not project findings |
| PostgreSQL findings | actual observed and validated project-specific occurrences |
Tool metadata and capability metadata remain in their respective registries. One weakness may map to multiple rules; a CWE is not a vulnerability instance. OWASP categories are many-to-many mappings, not unique identities. Use CWE for weakness classification, CVE/OSV/NVD for published advisory records, OWASP Top 10/API Security and ASVS for risk/control mapping, FIRST CVSS for severity, EPSS/KEV for applicable published CVEs. Import from approved sources → validate schema/license → normalize aliases → human review → immutable snapshot → pin per run. No automatic promotion to supported status. Sources: https://cwe.mitre.org/ ; https://osv.dev/ ; https://nvd.nist.gov/ ; https://owasp.org/ ; https://asvs.owasp.org/ ; https://www.first.org/cvss/ ; https://www.first.org/epss/ ; https://www.cisa.gov/known-exploited-vulnerabilities-catalog . Versions and licenses must be verified before importing.

## Catalog and coverage
Each weakness record has stable WK ID, name, CWE mappings, domain/family, description, prerequisite evidence predicates, rule/capability references, remediation guide, limitations and source version. Capabilities own language/framework, tool/check and support status. Example target entry: WK-001 session cookie Secure (CWE-614), Express configuration, exact setting and scope required, contextual deployment uncertainty disclosed. A catalog entry alone is never supported coverage.
| ID | Family / scope | Earliest target | Required evidence / limitation |
|---|---|---|---|
| WK-001 | session cookie Secure | Phase 1 | exact supported setting; deployment impact unknown if absent |
| WK-002 | vulnerable dependency | Phase 1 | resolved package/version, applicable pinned advisory; not exploitability |
| WK-003 | reviewed configuration | Phase 1 | exact supported setting and expected control |
| WK-004 | exposed secret | Phase 1 candidate | type/location only, redacted; no credential validity assumption |
| WK-005 | SQL injection CWE-89 | Phase 4+ candidate | supported dataflow and relevant sanitization context |
| WK-006 | XSS CWE-79 | Phase 4+ candidate | context-specific evidence and encoding assessment |
| WK-007 | command injection CWE-78 | Phase 4+ candidate | supported source-to-sink evidence |
| WK-008 | API declaration/configuration | Phase 2 | contract pointer or dated observation; no inferred runtime behavior |
| WK-009 | authorization mismatch | Phase 3 | verified role/route/policy links and behavior evidence if claimed |
| WK-010 | path traversal/SSRF/file handling | Phase 4–Phase 6 candidates | separate family predicates and positive/negative cases required |
| WK-011 | crypto/data protection/authentication | Phase 4–Phase 6 candidates | specific control, context and verified evidence |
| WK-012 | business logic | Phase 3 candidate | explicit business invariant, relevant linked evidence |
| WK-013 | live web/API checks | Phase 5 authorized | scoped authorized observation and family verification |
These are initial planning groups, not an exhaustive catalog or a claim of detection. Split umbrella groups into individual canonical definitions before implementation; no ambiguous IDs used in published findings. States: planned, implemented, integrated, functionally_verified, supported, unsupported. Only supported checks with exact versions, evidence predicates and functional test evidence are advertised. In the tree two checks are supported: the Express session cookie rule (`CAP-WK-001-express-session`), promoted on 6 December, and the PyPI lockfile check (`CAP-WK-002-pypi-lockfile`), promoted on 7 December on the pinned PyPI snapshot. The npm lockfile check and the packaging checks that arrived with the Python work are implemented, and none of them is advertised as supported coverage until its predicates and functional tests are in place. Every run reports actual executed, excluded, failed, unsupported and budget-limited scope. The advertised list is the registry's, and the coverage page is generated from that registry rather than written beside it: `scripts/generate_coverage_matrix.py` produces it from the same loader the pipeline uses, and CI fails when the committed page and the registry disagree.

## End-to-end pipeline
| Stage | Input → output | Failure handling |
|---|---|---|
| 1 Scope | actor/artifact/target → authorized scope | reject unauthorized |
| 2 Ingest | accepted bytes/ref → immutable normalized snapshot or evidence artifact | reject malformed; explicit exclusions |
| 3 Inventory | snapshot → files/packages/routes/symbols | record parse or inventory gaps |
| 4 Plan | scope + capabilities → versioned DAG | unsupported/insufficient coverage |
| 5 Analyze | eligible checks → raw results and observations | bounded retries, preserve partial results |
| 6 Context | observations and scoped retrieval → AI candidates | abstain on missing context/model failure |
| 7 Evidence | locators → resolved redacted references | reject invalid/foreign/stale references |
| 8 Correlate | candidates + evidence → root-cause groups | keep uncertain matches separate |
| 9 Validate | groups + family predicates → decisions | needs review or reject if insufficient |
| 10 Risk | validated occurrence + verified context → assessment | unknown values explicit |
| 11 Publish | findings/coverage → immutable report | fenced atomic publication; no fabricated success |
| 12 Follow-up | report → guidance, approved proposal/recheck when eligible | no writes without current approval |
Every stage has task ID, owner, versioned contracts, preconditions, attempt, budget, status and recorded output. Planner and orchestration behavior are owned by [intelligence](04-intelligence.md). Data shape is owned by [data](03-data-and-contracts.md).

## Analysis methods
SAST uses reviewed supported rules and exact source locators; dependency analysis matches resolved lockfile inventory to pinned advisories; configuration checks use explicit expected controls; secrets detection reports redacted type and location only. Phase 2 parses OpenAPI JSON/YAML local references with safe limits, analyzes declarations and imported sanitized observations separately. Phase 3 compares internal policy with verified links to source or observed behavior; contradiction is preserved, not resolved by a model vote. Business logic analysis requires explicit invariant and evidence. Phase 5 uses a separate authorized runner, bounded non-destructive approved checks and the same observations/evidence pipeline; no automatic target discovery outside approved scope. Begin in dedicated labs, external use subject to authorization and isolation requirements in [platform security](06-platform-security.md). No source execution or target interaction is introduced into earlier phases.

## Evidence and validation
Evidence levels (TraceX convention, not an external standard): E0 invalid/missing; E1 resolvable and attributable; E2 relevant to claim; E3 all family predicates satisfied with contradictions addressed; E4 additional independent verification in an authorized environment. E1 does not imply a valid vulnerability. `validated` requires E3 or stronger; `needs_review` retains plausible but incomplete evidence; `rejected` excludes unsupported claims from confirmed counts. Which family a weakness uses is data (`catalog/families.json`), and the predicates themselves stay in code, because a predicate is logic rather than a fact. A weakness recorded as `none` has no predicates and can never reach E3; a weakness the file does not mention is treated the same way, which is the safe direction. A tree whose file is missing or unreadable does not start, so no fallback can quietly restore the mapping as it stood before it moved into data; the older table stays in the code only as the record a test compares the file against. Family predicates MUST specify required locator, context, expected control, contradictory conditions, accepted evidence and known blind spots. For WK-001 require exact supported configuration, effective setting evidence and scope; for WK-002 require matching ecosystem/package/version and advisory range with pinned version; for WK-004 require redaction verified and no raw secret; for WK-008 distinguish declared from observed; for WK-009 require verified role/resource/action and linked scope. Other families cannot be enabled until specific predicates and tests exist. AI review can propose interpretations, never bypass a failed scope or evidence validation. No inference of exploitability from an advisory match alone.

## Correlation and lifecycle
Normalize tool and agent outputs into observations; retain original source attribution. Resolve evidence to immutable artifacts, then create candidates. Group by project/asset, canonical weakness/advisory aliases, logical root cause and locator; never merge on CWE or file alone. Typed evidence relationships support claims, contradiction and provenance; PostgreSQL relational links suffice. Stable fingerprint excludes run ID and snapshot digest; occurrences pin exact revisions. Uncertain cross-revision matches require review. Validation states: candidate, needs_review, validated, rejected. Remediation states: open, in_progress, resolved, accepted_risk, false_positive (human reason and audit). Observation states: new, existing, not_observed, not_comparable. Do not automatically resolve absent findings. Compare scope, rules, tool versions, applicable coverage and revision before claiming change.

## Risk policy RISK-001
CVSS v4.0 preferred when complete vector justified, preserve supplied v3.x advisory score/version separately; do not combine or silently convert. Use standard score calculator and test known vectors against FIRST reference. Unknown mandatory metric → severity unassessed unless labeled provisional with rationale, source and missing metrics. Technical severity band: none 0; low 0.1–3.9; medium 4–6.9; high 7–8.9; critical 9–10. Confidence high = all family evidence requirements satisfied and no unresolved contradiction; medium = credible but contextual gap; low = unverified indicator; unknown = not assessed. Confidence does not change CVSS. Evidence validation determines validation state separately. EPSS/KEV only for matching published CVE, date and source pinned; unknown remains unknown. Business asset importance defaults unknown; owner can set low/medium/high/critical.

Priority policy: rejected → excluded; needs review → triage (high-impact suspicion expedited but not confirmed); validated + critical severity → P0; high → P1; medium → P2; low/none → P3; unassessed → triage. Escalate one band for validated findings with confirmed exposed critical asset or matching KEV, preserve explanation and original severity; never downgrade on unknown reachability. Owner override requires reason and audit, does not rewrite calculated severity. In Phase 1 the override is a priority decision on the finding (`PUT .../findings/{id}/override`, ADR-030): append-only, a required reason, it replaces the computed priority in later scans and leaves stored reports exactly as they were. It is not the Phase 4 disposition: accept/reject triage with reasons is still Phase 4 design, and the finding's remediation state allows only `open` until then. Proposed tiers P0 immediate triage, P1 next urgent sprint, P2 planned remediation, P3 backlog, not guaranteed SLA. Policy version pinned per assessment. Tests cover boundaries, unknown inputs, stale advisory enrichment, false-positive disposition, override audit.
## Remediation and reports
Phase 1 provides reviewed guidance and verification suggestions. Phase 4 allows supported patch previews against an exact pinned base and approved diff; apply to a separate copy or authorized GitHub branch, never modify original input. Recheck the changed revision with comparable checks and report regression/coverage; PR opened, merged and verified are distinct events. Unsupported fixes remain developer review. Approval and write permissions are governed by platform security. Report summary separates validated findings from needs-review candidates and coverage gaps. Dashboard, JSON and PDF/SARIF (when enabled) read the same saved projection; no regenerated risk scores on export. The PDF is the short form of it, findings and limitations with the per-check detail left to the app, and it prints no coverage table and no run metadata; the run-specific limitations come first with their stored numbers, and the standing policy text follows unnumbered under its own heading. Include affected revision, evidence source, validation status, CVSS vector/version if known, confidence, priority rationale, suggested fix and limitations. No report represents a certificate of security.

## Target weakness inventory and implementation and support criteria
The following inventory refines the existing planning groups into candidate specific weakness types. It is a scoped roadmap, not a complete enumeration of all web vulnerabilities. Parent groups WK-010 through WK-013 and any other umbrella labels must not be published as specific weakness identities. CWE mapping must be verified against the official catalog before enabling; where the mapping depends on the exact condition, leave it unresolved rather than guessing. Each row requires a positive and a clean fixture, missing-context fixture, exact locator and reviewed remediation. Rows specify target scope, not claims of current support.

**10 December 2026:** `catalog/weaknesses/` is authoritative for every weakness the product implements. Where this table and the catalogue disagree, the catalogue is right and `docs/gaps.md` lists each difference by number. The table stays as the design baseline it was written as; it is not a list of what ships.

| Candidate | Parent group | Condition / reference | Earliest | Required validation and boundary |
|---|---|---|---|---|
| WK-014 | WK-003 | insecure cookie HttpOnly (CWE-1004) | Phase 1 | effective supported setting and cookie purpose; framework defaults accounted for |
| WK-015 | WK-003 | debug configuration exposure | Phase 1 | effective configuration and deployment context; development-only setting not automatically production vulnerability |
| WK-016 | WK-003 | permissive cross-origin configuration | Phase 1 candidate | exact policy and credential/context relationship; no claim from wildcard alone |
| WK-017 | WK-004 | hardcoded credential (CWE-798) | Phase 1 candidate | redacted type and location; distinguish fixtures and placeholders; no external verification |
| WK-018 | WK-010 | path traversal (CWE-22) | Phase 4+ candidate | relevant dataflow, path handling and boundary; unresolved sanitization prevents confirmation |
| WK-019 | WK-010 | server-side request forgery (CWE-918) | Phase 4+ candidate | relevant destination control and boundary evidence; unknown runtime routing disclosed |
| WK-020 | WK-010 | unrestricted dangerous file upload (CWE-434) | Phase 4+ candidate | upload constraints and storage/serving context; file extension alone insufficient |
| WK-021 | WK-011 | missing authentication (CWE-306) | Phase 3 candidate | intended authentication requirement and effective route/control evidence |
| WK-022 | WK-009 | missing authorization (CWE-862) | Phase 3 candidate | verified subject, action, resource, expected policy and effective behavior evidence |
| WK-023 | WK-009 | incorrect authorization (CWE-863) | Phase 3 candidate | explicit policy mismatch and verified context; distinguish from missing authentication |
| WK-024 | WK-011 | inadequate password hashing (CWE-916) | Phase 4+ candidate | exact algorithm and actual password storage purpose; test code excluded |
| WK-025 | WK-011 | weak cryptographic algorithm (CWE-327) | Phase 4+ candidate | security-sensitive use and algorithm evidence; non-security checksum excluded |
| WK-026 | WK-011 | cleartext transmission (CWE-319) | Phase 4+ candidate | sensitive data and actual applicable transport context |
| WK-027 | WK-011 | sensitive information in logs (CWE-532) | Phase 4+ candidate | identifiable sensitive field and logging path; redacted evidence |
| WK-028 | WK-011 | cross-site request forgery (CWE-352) | Phase 4+ candidate | relevant state-changing request, ambient credentials and effective protection context |
| WK-029 | WK-011 | insecure session expiration | Phase 4+ candidate | effective lifetime and applicable security requirement |
| WK-030 | WK-008 | OpenAPI security declaration gap | Phase 2 | exact operation pointer, inherited security configuration and explicit expected policy; declaration only |
| WK-031 | WK-008 | observed sensitive response exposure | Phase 2 candidate | sanitized attributed response and expected data access context; no invented runtime behavior |
| WK-032 | WK-012 | business invariant violation | Phase 3 candidate | owner-supplied invariant, verified state and evidence of contradiction; no assumption about intent |

WK-001, WK-002 and the specifically defined WK-005 through WK-007 retain their baseline meanings. Before enabling the relevant checks, replace generic group-level WK-003, WK-004, WK-008, WK-009 and WK-012 references with precise approved capability mappings; retain the original group IDs for historical traceability. Dynamic analysis is a method, not a weakness category: WK-013 is a planning group only, and live observations map to specific weakness identities. A supported detection method in one technology does not automatically apply to another.

The numbers in this table are the design's. The code currently uses WK-017 for a dependency from a non-registry source, WK-018 for a lockfile that resolves without TLS, WK-019 for npm configuration, and WK-020 to WK-023 for Python packaging: index configuration, an install-time hook, an unpinned requirement and a non-registry dependency. Renumbering the code would rewrite the ids that findings, rules and reports already carry, so the difference is recorded in the gap ledger rather than fixed here, and this table stays the design baseline it was written as.

### Knowledge and rule maintenance
Import from approved sources into a staging area; validate schemas, provenance, mapping aliases and licenses; review diffs; publish a versioned immutable manifest and retain previous versions for reproducibility. Separate canonical weakness identity from external advisory aliases and detection rule IDs. Advisory refresh must not retroactively rewrite previous reports. Rule definitions reference capability and weakness IDs, supported technology, prerequisites, validation predicates, guidance and positive/negative fixtures. Tool-native output IDs map through reviewed adapters; unknown IDs remain unmapped observations. Coverage views derive from the capability registry and actual check outcomes. Removing a rule or changing its semantics requires a compatibility decision for historical comparisons.

### Detailed stage responsibilities
| Stage | Owner | Required output and completion test |
|---|---|---|
| Scope | API/security | owned intent, current authorization; denial creates no executable task |
| Ingest | ingestion | verified immutable object version, normalized artifact and exclusions; duplicate finalize idempotent |
| Inventory | code intelligence | files/packages/routes/symbols or evidence inventory with parse gaps |
| Plan | planning | frozen task DAG, versions, scope and explicit applicability dispositions |
| Analyze | tool adapters | bounded raw outputs, normalized observations and coverage; parse failure quarantined |
| Context | specialists | typed candidates or abstention with permitted evidence references |
| Evidence | evidence service | resolved locators, provenance, redaction and digest verification |
| Correlate | correlation | root-cause groups with typed supporting/contradicting links; uncertain matches separate |
| Validate | validation | append-only policy decision and predicate results; no unsupported promotion |
| Risk | risk module | versioned assessment and unknowns; pending candidates use triage rather than confirmed severity claims |
| Publish | findings/reporting | atomic report and coverage projection under current lease |
| Follow-up | remediation/history | guidance, approved exact-base proposal and comparable verification as applicable |

### Evidence and comparison procedure
Resolve references against project, asset, run, artifact version and exact locator. Check byte/span boundaries and content digest before rendering or sending evidence to a model. Store supporting, contradicting and provenance links as typed relationships; a reference alone is not proof of the associated assertion. Validation checks family predicates and records pass/fail/unknown separately. Missing or conflicting material evidence requires abstention or needs_review. Deduplication groups candidates only where canonical identity and logical root cause match; retain all sources and contrary evidence. For cross-review matching, compare stable identity plus compatible scope and capability versions. A missing finding is not resolved unless a comparable recheck establishes the relevant condition is absent; record not_comparable when coverage changed.

### Risk decision examples
| Input | Output |
|---|---|
| Validated finding with fully justified CVSS vector | calculate technical severity using approved calculator; apply RISK-001 priority independently |
| Advisory match with supplied versioned score | preserve source vector/score and label advisory severity; do not claim application exploitability |
| Missing required technical context | unassessed severity and explicit missing metrics; triage |
| Plausible but incomplete candidate | needs_review; exclude from confirmed counts; expedited triage where warranted |
| Human accepted risk | audited remediation disposition; technical severity and historical report unchanged |
| Stale or unrelated advisory enrichment | do not use for escalation; record unavailable/stale |

### Remediation lifecycle
Phase 1 guidance references reviewed weakness-specific guidance and limitations. Phase 4 proposal creation requires a supported finding and immutable base. The proposal records affected files, diff digest and expected verification checks. Approval binds exact proposal and current authority; application to a separate copy must not modify the original. GitHub publication uses a separately authorized write integration. Recheck records new revision, compatible coverage, residual findings and regressions; distinguish proposal accepted, change delivered, merged and verified. Exports render the saved report and reference the same occurrence IDs. Do not claim a fix is verified merely because a patch applied or a PR was merged.
