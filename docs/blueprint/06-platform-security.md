# TraceX — Platform security

**Status:** technical design baseline; implementation status must be verified in the product repository. **Owner:** Platform security. [Index](README.md).

## Trust model
Assets: accounts, source, credentials, findings, authorization grants, model context, job state and audit records. Actors: owner, authorized member (Phase 6), operator, untrusted artifact author, external provider and compromised dependency. Boundaries: browser/gateway/API, account/project, object store, worker/analyzer, gateway/provider, GitHub read/write, test and Phase 5 live runner. Treat uploaded content, tool results, model outputs and external observations as untrusted data. Authorization is enforced in code, never delegated to model judgment.

| Threat | Preventive control | Required negative test |
|---|---|---|
| cross-account access | scoped queries, composite ownership, authorized object downloads | foreign project/evidence/export/cache ID denied |
| CSRF/session abuse | session token checks, same-origin gateway and CSRF, secure cookies | cross-origin mutation denied; expired token rejected |
| malicious archive | size/count/ratio limits, reject traversal/symlinks, no execution | oversized, nested/escaping entry rejected |
| upload version race | pin finalized version and hash | reused upload URL cannot change reviewed bytes |
| malicious scanner config | approved local config only, read-only source, no egress | uploaded rule/config cannot suppress expected check or initiate network |
| runtime escape/resource exhaustion | isolated non-root process, read-only filesystem, limits, no host socket, dedicated host | egress/CPU/memory/process/timeout checks on actual runner |
| prompt injection | structured outputs, scoped read tools, separate policy authority | untrusted instructions cannot grant access or write |
| memory poisoning | provenance and trust state; no promotion into instruction store | stored malicious text cannot change next run policy |
| provider leakage | BYOK secret reference, minimum context, redaction and explicit sharing setting | secret canary absent from logs/model/export |
| stale worker | lease fencing, atomic publish | expired worker cannot overwrite successor |
| unapproved remediation | exact diff/base/target/expiry, recheck revocation | stale/revoked approval rejected, duplicate PR suppressed |
| unsafe live testing | separately verified target grants, deny-by-default network, hard limits and kill switch | out-of-scope/revoked/expired target denied; lab-only initial tests |
| scheduled carryover | current authorization and policy rechecked at trigger and execution | revoked membership/target stops pending task |
| supply chain | pinned dependencies/images, reviewed licenses and rules, CI integrity | unapproved version or rule not loaded |

## Access and privacy policy
Phase 1–Phase 5 private owner only, account connection ownership separate. Operators use least privilege; no routine raw-source access. Phase 6 roles owner, maintainer, reviewer, viewer with explicit permission matrix: owner manages membership/approval; reviewer runs authorized review and triages; viewer reads permitted reports only; write approval remains designated owner/maintainer. Revocation invalidates current grants; queued jobs recheck on claim and before sensitive action. Use 404 for inaccessible project objects, no enumeration. S3 private, encryption in transit/at rest, short-lived scoped URLs, no public buckets. Never log API keys, source snippets, raw prompts or raw tool results. Model sharing is opt-in per account policy, read per run rather than once per review, so turning it off stops source going out for the remaining tasks of a review already running; explain external processing and BYOK. If no allowed model call, keep static results and mark partial. A report body stores source text, as the accepted artifact does: a finding's code block is masked for the credential shapes the product recognises before it is written, and a secret in a shape the masker does not recognise is stored as written, so anything that treats the report body as free of source, an export, a log or a model request included, has to know. Retention and purge already cover it, because reports are in the purge list. 

## Retention and response (decided values)
Temporary uploads expire after 24h; raw diagnostic outputs 30d; accepted artifacts and reports while the project is active, with a 48-hour restore window after a delete and then permanent deletion; audit 365d; backups 35d. These are the values in `configs/limits.json`, chosen as starting values rather than measured. Two of them are declared without an enforcement path: raw diagnostics have no store to expire, and nothing in the repository takes or expires a backup. The upload and purge windows are enforced by the maintenance pass, which runs on an interval, so they are a minimum rather than a promise. The gap ledger names which are enforced. P1 verifies hosting and privacy requirements before production. Delete project revokes access immediately, stops jobs/schedules, queues purge and records completion; backup expiry disclosed. Incident handling: stop affected runner, revoke credentials, isolate account/project, preserve minimal audit evidence, investigate, notify authorized owner as appropriate, recover and record regression. No compliance certification implied.
## Identity and session enforcement
FastAPI owns email and password sign-in (ADR-015): argon2id password hashes; 5 failed sign-ins lock the account for 15 minutes, and a wrong password, an unknown email and a locked account all get the same generic 401; password reset is a single-use link sent over SMTP (30-minute token, only its hash stored, every session of the account revoked on confirm); no external identity provider and no redirect-based login. Rotate opaque session identifier after login; store only hashed session identifiers server-side with expiration/revocation and encrypted provider credentials if needed. Cookie Secure, HttpOnly, SameSite=Lax, Path=/; no browser localStorage tokens. Mutations require CSRF token bound to session and allowed Origin; cross-origin requests denied by default; no wildcard credentialed CORS. The GitHub install flow leaves the site and comes back, so the state it carries is bound to the session that started it and only its hash is stored; one attempt is in flight at a time, the callback compares the state and clears it, and a state issued to one session is refused for another, so a replayed callback registers nothing. Logout revokes session. Rate-limit login, uploads, reviews and model calls. React route guards do not authorize backend operations. Render untrusted content as escaped text, CSP and frame restrictions; no raw HTML from evidence or models.

## Enforcement invariants
| ID | Mandatory invariant | Negative test |
|---|---|---|
| SEC-001 | Every read/write uses current identity and project scope | cross-account ID denied |
| SEC-002 | Agent output never grants tool or data authority | forged tool request rejected |
| SEC-003 | Only pinned registered tools and approved settings execute | unknown tool/config rejected |
| SEC-004 | Artifacts and memory are untrusted data, never control instructions | persistent instruction ignored |
| SEC-005 | Secrets never enter public responses or telemetry; minimize provider context | synthetic canaries absent |
| SEC-006 | Changes require exact-base, exact-diff current approval | stale/revoked approval denied |
| SEC-007 | Live review requires verified current scope and approved plan | expired or out-of-scope denied |
| SEC-008 | Scheduled work rechecks authorization at trigger and action | revoked schedule cannot run |
| SEC-009 | Fenced current lease required for writes | stale worker cannot publish |
| SEC-010 | Security checks fail closed; cancellation terminates outstanding work | enforcement outage denies side effect |

## Runtime and ingestion policy
ZIP handling rejects absolute/escaping paths, symlinks, special entries, excessive compression ratio and oversized content; never execute archive content. Disable untrusted build scripts, scanner settings, external contract references and repository submodule fetching by default. Use approved GitHub installation scopes, pinned commit, bounded fetch and no arbitrary repository clone URL. Static analyzer runtime: dedicated Linux host, non-root, read-only source and root filesystem where feasible, bounded scratch, CPU/memory/process/time limits, deny network, no host socket or credentials; verify actual runtime isolation rather than assuming containers alone are sufficient. Model adapter gets only permitted redacted snippets and approved endpoint. Secret detection is not a guarantee that all secrets are removed. Raw outputs restricted to authorized support workflows; public projections allowlist fields.

## Controlled live and write actions
Phase 4 write grant is distinct from read-only GitHub integration. Bind approval to actor, project, repo, target branch, base commit, diff digest and expiry. Recheck permission and exact base immediately before action; revoked or stale means no write. Record branch/commit/PR references for idempotent retries, never silently approve changed diff. Customer merges under repository rules. Phase 5 live runner starts in dedicated authorized lab; external targets require verified control or documented permission and explicit approved scope, time window, allowed methods and budgets. Separate network zone, deny-by-default egress and validated target scope at every action; prevent access to unrelated private services; stop on scope uncertainty, revocation, expiry or emergency stop. No unbounded discovery, arbitrary commands or destructive checks. Phase 6 schedules do not inherit perpetual authority; reauthorize at trigger and before execution, no replay of expired approval. 

## Role matrix and auditing
Phase 1–Phase 5 project owner only. Phase 6 owner manages membership and grants; maintainer may approve explicitly delegated remediation; reviewer may run authorized reviews and triage; viewer reads permitted reports only. No role automatically authorizes live targets or repository writes. Record actor, project, action, target, decision, request ID, policy version and timestamp for privileged actions; omit secrets and raw code. Access revocation invalidates sessions/grants as applicable and cancels affected work. Audit deletion and backup expiry. Security acceptance tests are owned by [testing](07-testing.md); operational incident procedures by [delivery](08-delivery.md).

## Threat-control-verification matrix
This matrix supplements the enforcement invariants and assigns test coverage; the testing specification owns the test definitions. Controls are planned until verified on the actual deployment.
| Threat | Required control | Evidence / test family | Earliest |
|---|---|---|---|
| Cross-account project access | server authorization on every resource; composite scope constraints | TEST-001/012 negative reads and writes | Phase 1 |
| Session theft or cross-site mutation | secure cookie, rotation, CSRF and origin checks | TEST-001/012 session lifecycle | Phase 1 |
| Malicious archive or object substitution | bounded archive validation and immutable version pin | TEST-002/012 malformed and substituted input | Phase 1 |
| Tool privilege escalation | approved adapters, isolated execution and denied default egress | TEST-005/012 runner enforcement | Phase 1 |
| Prompt injection in source or tool output | separate trust domains, scoped retrieval and deterministic effect controls | TEST-006/012 adversarial fixtures | Phase 1 |
| Persistent untrusted instructions | typed memory, provenance and current authorization | TEST-006/012 cross-run retrieval | Phase 1 |
| Model key or customer data leakage | managed secrets, outbound minimization and redacted logs | TEST-003/012 captured output checks | Phase 1 |
| Stale worker write or duplicate publication | lease fencing, idempotent job and transaction | TEST-004/012 concurrency regression | Phase 1 |
| External contract resolution | bounded local parser with remote resolution disabled | TEST-007/012 network denial | Phase 2 |
| False evidence association | versioned link verification and scope denial | TEST-008/012 cross-artifact mismatch | Phase 3 |
| Unauthorized repository modification | separately scoped write grant and exact approval | TEST-009/012 stale/revoked approval | Phase 4 |
| Unauthorized live requests | separate runtime, current target scope and stop | TEST-010/012 lab boundary tests | Phase 5 |
| Revoked schedule or team membership | trigger-time and action-time reauthorization | TEST-011/012 revoked job tests | Phase 6 |
| Vulnerable dependency in TraceX | pinned lockfiles/images, reviewed upgrades and inventory | TEST-012/014 supply-chain and rollback | all |
| Data loss or unavailable service | encrypted backup, restore and bounded recovery | TEST-014 recovery drill | Phase 1 onward |

### Security acceptance procedure
For each phase, enumerate new trust boundaries and external effects; review the role matrix and data handling before implementing them. Test positive authorization and denial independently, including revoked access during a queued or running job. Capture redacted audit evidence and ensure error responses do not disclose foreign resource existence. A failure of a security invariant requires correction or disabling the affected unsafe operation. Incident handling records scope, affected versions, containment, evidence preservation and recovery; remediation and credential rotation require authorized operators. Do not claim that prompt filtering or containerization alone guarantees isolation.
