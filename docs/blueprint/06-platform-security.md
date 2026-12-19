# TraceX — Platform security

**Design baseline.** Owns authorization, the operator boundary, identity, isolation, retention and audit.
[Index](README.md).

## Two people, not a role matrix

- **The actor** owns their projects and everything in them. Every read and every write is scoped to the account that
  signed in, and a project the actor does not own is a 404 with the same body a nonexistent one returns.
- **The operator** runs the deployment. The operator has no route in the application that returns a project's source,
  files or raw tool output, and the boundary is enforced in the application rather than promised in a policy.

There is no membership, no invitation and no second person on a project. That is a product decision, and it is what makes
the authorization model short enough to read in one place.

## Authorization in one place

Every route the API answers has a row in the policy table
(`backend/src/tracex/security/authz_matrix.py`), stating who may call it, what ownership it proves and whether it needs a
session. The table is the only place an access decision is written down:

- A test drives every row through the running app and checks the answer.
- A test fails when a registered route has no row, so a route cannot be added without a decision.
- The published matrix in [security](../security.md) is generated from the table and from the app, and a test fails when
  the page, the table and the app disagree.

The order of checks is fixed: the session first, then the origin and CSRF for a mutation, then ownership of the object in
the path, then the body. A caller without a session is never told whether its body or its ids were valid, and a foreign id
is a 404 before an idempotency key, a quota or a write is reached.

Denials are audited: a CSRF failure, an origin failure and a project access refusal each write an audit row in their own
transaction, because the request's transaction rolls back when the request fails.

## The operator boundary

The design takes the strongest version that is true on a single-operator deployment, and says where it stops.

1. **No routine path.** No admin screen, admin route or admin API returns a project's source, files or raw tool output.
   The boundary lives in the application: the policy table decides every route, and the tests above make an admin surface
   impossible to add quietly. This buys: nobody reaches a customer's material by being an operator. It buys nothing about
   the database.
2. **Break-glass is not built, and there is nobody for it to be about.** The strongest version of this part of the
   design is one named procedure, outside the API, that writes a record - who, when, why, and which project - with the
   owner seeing it on their own project, because an access the customer cannot see does not exist. That buys the access
   never being silent, and it never buys prevention, because the operator holds the credentials. On one machine the person
   who runs it is the person whose projects are on it, so there is no second party for a record to be about, and no such
   procedure is built or planned ([ADR-056](../adr/056-the-project-runs-locally-only.md)). What this chapter claims is
   item 1: the application gives the operator no path.
3. **Encryption at rest is not a property of this build, and is not claimed.** Artifacts are written as they are: the
   local store writes the bytes to a directory on the machine that runs the stack, and nothing on the artifact path reads
   a key. A reader of that directory reads the source. What stands between the two is the machine's own access control,
   not the application. The claim that artifacts were encrypted with a key held in a deployment's secret store was
   removed from this chapter on 19 December 2026 rather than implemented
   ([ADR-056](../adr/056-the-project-runs-locally-only.md)).
4. **The residual risk, named.** Whoever can read the database and the machine's files can read the bytes. Removing that
   needs a key the operator does not hold, and the worker needs the plaintext during a review, so the key would have to be
   unwrapped inside a trust domain the operator does not control - a customer-managed KMS authorizing each review, or
   confidential computing. Neither exists in this build. The guarantee is about the application, not about physics,
   and the chapter says so rather than implying more.

## Identity and session

Sign-in is an email address and a password, owned by TraceX ([ADR-015](../adr/015-email-password-authentication.md)). A
password is stored as an argon2id hash. Five failed sign-ins lock the account for fifteen minutes, and a wrong password,
an unknown email and a locked account all answer the same generic 401. A password reset is a single-use link over SMTP: a
30-minute token, only its hash stored, every session revoked on confirm, and the service refuses to start outside
development without a relay configured ([ADR-021](../adr/021-password-reset-delivery.md)).

A session is an opaque identifier in an HttpOnly cookie, stored server-side as a hash, rotated at sign-in, revoked at
logout, and never kept in browser storage. A mutation carries an `Origin` on the allow list and a CSRF token bound to the
session. The GitHub install flow leaves the site and returns, so the state it carries is bound to the session that started
it, only its hash is stored, one attempt is in flight at a time, and a state issued to one session is refused for another.

## Secrets

Provider keys live in a secret store and only a reference reaches the database. The local store encrypts with the
deployment secret; the AWS store uses Secrets Manager. A missing or undecryptable secret is definitive; a store outage is
retryable; neither falls back to another provider. Key material, source snippets and raw prompts never reach telemetry, and
the log redaction covers the first line written after a crash.

## Isolation

The analyzer runs with no network, a read-only source tree, bounded scratch, a wall-clock timeout and memory and process
limits, under bubblewrap by default and rootless Podman when the deployment selects it
([ADR-040](../adr/040-rootless-podman-analyzer-backend.md)). The analyzer never receives database credentials, model keys
or a host socket. The isolation suite runs the limits as tests on the selected runtime, and a host that cannot enforce a
limit is a finding rather than an assumption.

Uploaded content is untrusted data everywhere: an archive is validated for path traversal, symlinks, special entries, size
and compression ratio, and never executed. Tool output, model output and imported observations are data. A prompt
injection in a source file is a finding about a file, never an instruction to the agent.

## Retention

| Value | Design | Enforced |
|---|---|---|
| Temporary uploads | expire after 24 hours; the maintenance pass marks an abandoned intent expired and deletes its bytes | yes |
| Deleted project | a 48-hour restore window, then permanent deletion of rows, object versions and derived data | yes, on the maintenance interval, so a minimum rather than a promise |
| Audit | 365 days, dropped by partition | yes |
| Raw diagnostics | 30 days | yes: the maintenance pass deletes the stored tool output past it |

The values are in `configs/limits.json` and are starting values, not measured ones. A value without an enforcement path is
named in [gaps](../gaps.md) rather than described as enforced.

## Audit

Privileged actions write an append-only row: the actor, the project, the action, the target, the decision, the request id,
the policy version and the time, with no secret and no source. The table is partitioned by month and the maintenance pass
drops whole partitions past the retention window, so the trigger that makes the table immutable is never asked to delete a
row. Deleting a project keeps its audit rows with the project reference cleared.

## Invariants

| ID | Invariant | Negative test |
|---|---|---|
| SEC-001 | Every read and write uses the current identity and project scope | a cross-account id is denied |
| SEC-002 | Agent output never grants tool or data authority | a forged tool request is rejected |
| SEC-003 | Only pinned, registered tools and approved settings execute | an unknown tool or config is rejected |
| SEC-004 | Artifacts, tool output and imported observations are data, never instructions | a persistent instruction is ignored |
| SEC-005 | Secrets never enter a response or telemetry, and provider context is minimal | a synthetic canary is absent |
| SEC-006 | A write to a repository requires an exact base, an exact diff and a current approval | a stale or revoked approval is denied |
| SEC-009 | A write requires the fenced current lease | a stale worker cannot publish |
| SEC-010 | Security checks fail closed, and cancellation stops outstanding work | an enforcement outage denies the side effect |

SEC-006 is phase 4, and everything else is enforced in phase 1 and 2. SEC-007 (a live review needs a verified scope) and
SEC-008 (scheduled work rechecks authorization) were withdrawn with the live-review and schedule work on 19 December
2026, and their numbers are not reused ([ADR-056](../adr/056-the-project-runs-locally-only.md)).
[quality](../quality.md) maps each invariant to the tests that hold it.
