# Security

How a request is authorized, what the tools and capabilities cover, and the hybrid path that reads source and
dependencies through a model.

This page replaces two folders that described one subject: the security folder held the authorization matrix and the
invariant map, and the security-analysis folder held the coverage matrix and the hybrid integration page.

The coverage matrix is generated from the engine and belongs to the evidence work; the authorization matrix is checked by
`backend/scripts/export_authorization_matrix.py`.

<!-- generated: authorization-matrix -->
## Authorization matrix

Every route the API answers, who may call it, and what a caller who must not have it gets instead. Generated
from the policy table in `backend/src/tracex/security/authz_matrix.py`. Do not edit this section by hand: change the
table and run `python backend/scripts/export_authorization_matrix.py`. Two tests keep it true. One fails when this
section, the table and the running application disagree; the other drives every row below through the app and
checks the answers.

### How a request is checked

1. **Session.** `principal_dep` resolves the `tx_session` cookie to an account. A missing cookie, an expired
   session, a revoked session and a disabled account all answer `401 unauthenticated`. This runs first, so a
   request without a valid session is never told whether its body or its ids were valid.
2. **Origin and CSRF.** A signed-in mutation must carry an `Origin` header on the configured allow list and the
   `X-CSRF-Token` bound to that session: an HMAC over the stored session token hash, so it changes when the
   session rotates. Either failure is `403 forbidden`. The four `/auth` routes run before a session exists, so
   they check `Origin` only, carry no CSRF token, and are rate limited per client address.
3. **Ownership.** A project in the path must belong to the calling account and still be active. A model
   connection must belong to the calling account and not be revoked. A foreign object and a nonexistent one get
   the same `404 not_found` with the same body, so the API never tells a caller that someone else's id exists.
   The check runs inside the handler, after the body is validated and before any work: a foreign project id
   with a valid body is a 404 before the idempotency key, the active-scan limit, the archive limits or any
   write is reached. A malformed body is 400 or 422 first, and says nothing about the ids in the path.
4. **Denials are recorded.** `csrf.origin`, `csrf.token` and `project.access` are written to `audit_events` with
   `outcome = 'denied'` in their own transaction, because the request transaction rolls back when the request
   fails. Model-connection denials raise `404` without an audit row.

### The matrix

`Caller` says who may reach the route. `Ownership check` says what the route proves before it does any work.
`CSRF + Origin` says what a mutation has to present. `Unauthenticated` and `Cross-account` are the answers the
tests assert for a caller with no session and for a signed-in caller naming another account's object.

| Method | Path | Caller | Ownership check | CSRF + Origin | Unauthenticated | Cross-account | Purpose |
| --- | --- | --- | --- | --- | --- | --- | --- |
| POST | `/auth/login` | Anyone, no session yet | - | Origin only | - | - | Sign in and issue a session |
| POST | `/auth/password-reset/confirm` | Anyone, no session yet | - | Origin only | - | - | Set a new password from a reset token |
| POST | `/auth/password-reset/request` | Anyone, no session yet | - | Origin only | - | - | Start a password reset |
| POST | `/auth/register` | Anyone, no session yet | - | Origin only | - | - | Create an account |
| GET | `/v1/account` | Signed-in account | - | - | 401 | - | The caller's own name, email and avatar |
| PATCH | `/v1/account` | Signed-in account | - | Required | 401 | - | Edit the caller's display name and username |
| GET | `/v1/account/code-sharing` | Signed-in account | - | - | 401 | - | Whether scans may send source code to a model |
| PUT | `/v1/account/code-sharing` | Signed-in account | - | Required | 401 | - | Choose whether scans may send source code to a model |
| PUT | `/v1/account/default-model` | Signed-in account | - | Required | 401 | - | Choose the caller's default review model |
| GET | `/v1/github/available-installations` | Signed-in account | - | - | 401 | - | Installations the App can see on GitHub, marked with what is already connected and by whom |
| GET | `/v1/github/install/callback` | Signed-in account | - | - | 401 | - | Take the browser back from GitHub, check the state, and register the installation |
| GET | `/v1/github/install/start` | Signed-in account | - | - | 401 | - | Send the browser to GitHub to install the App, with a state bound to this session |
| GET | `/v1/github/installations` | Signed-in account | - | - | 401 | - | List the caller's GitHub installations |
| POST | `/v1/github/installations` | Signed-in account | - | Required | 401 | - | Register an installation by numeric id (trusted client; 503 when App OAuth is configured) |
| GET | `/v1/github/installations/{github_connection_id}/repositories` | Signed-in account | Connection belongs to the caller and is not revoked | - | 401 | 404 | Repositories an installation grants |
| GET | `/v1/github/installations/{github_connection_id}/repositories/{owner}/{name}/refs` | Signed-in account | Connection belongs to the caller and is not revoked | - | 401 | 404 | Branches and tags of one repository the installation grants |
| GET | `/v1/github/installations/{github_connection_id}/repositories/{owner}/{name}/resolve` | Signed-in account | Connection belongs to the caller and is not revoked | - | 401 | 404 | The commit a branch, tag or commit id names now, resolved before an import |
| GET | `/v1/health` | Anyone | - | - | - | - | Liveness probe (kept for existing probes) |
| GET | `/v1/health/live` | Anyone | - | - | - | - | Liveness probe: the process answers |
| GET | `/v1/health/ready` | Anyone | - | - | - | - | Readiness probe: the database answers |
| POST | `/v1/logout` | Signed-in account | - | Required | 401 | - | Revoke the presented session |
| GET | `/v1/model-connections` | Signed-in account | - | - | 401 | - | List the caller's model connections |
| POST | `/v1/model-connections` | Signed-in account | - | Required | 401 | - | Store a provider key |
| GET | `/v1/model-connections/providers` | Signed-in account | - | - | 401 | - | Provider ids a connection may name, from the model catalogue |
| DELETE | `/v1/model-connections/{connection_id}` | Signed-in account | Connection belongs to the caller and is not revoked | Required | 401 | 404 | Revoke a connection |
| GET | `/v1/model-connections/{connection_id}/history` | Signed-in account | Connection belongs to the caller and is not revoked | - | 401 | 404 | Safe verification history of a connection |
| GET | `/v1/model-connections/{connection_id}/models` | Signed-in account | Connection belongs to the caller and is not revoked | - | 401 | 404 | Models a connection offers |
| POST | `/v1/model-connections/{connection_id}/rotate` | Signed-in account | Connection belongs to the caller and is not revoked | Required | 401 | 404 | Replace a connection's stored key |
| POST | `/v1/model-connections/{connection_id}/verify` | Signed-in account | Connection belongs to the caller and is not revoked | Required | 401 | 404 | Verify a connection with the provider |
| GET | `/v1/openapi.json` | Anyone | - | - | - | - | OpenAPI contract document |
| GET | `/v1/projects` | Signed-in account | - | - | 401 | - | List the caller's projects |
| POST | `/v1/projects` | Signed-in account | - | Required | 401 | - | Create a project |
| DELETE | `/v1/projects/{project_id}` | Signed-in account | Project belongs to the caller and is active | Required | 401 | 404 | Mark a project for deletion |
| GET | `/v1/projects/{project_id}` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | Read one project |
| PATCH | `/v1/projects/{project_id}` | Signed-in account | Project belongs to the caller and is active | Required | 401 | 404 | Rename a project |
| GET | `/v1/projects/{project_id}/artifacts` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | List artifact versions |
| POST | `/v1/projects/{project_id}/artifacts/finalize` | Signed-in account | Project belongs to the caller and is active | Required | 401 | 404 | Validate and record the artifact |
| GET | `/v1/projects/{project_id}/artifacts/{artifact_version_id}/inventory` | Signed-in account | Project belongs to the caller and the artifact version belongs to that project (404 otherwise) | - | 401 | 404 | Read the file inventory a scan stored for one artifact version |
| GET | `/v1/projects/{project_id}/assets` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | List assets |
| POST | `/v1/projects/{project_id}/assets` | Signed-in account | Project belongs to the caller and is active | Required | 401 | 404 | Register a source asset |
| PATCH | `/v1/projects/{project_id}/assets/{asset_id}` | Signed-in account | Project belongs to the caller and is active | Required | 401 | 404 | Declare an asset's exposure and business criticality |
| PUT | `/v1/projects/{project_id}/findings/{finding_id}/override` | Signed-in account | Project belongs to the caller and the finding belongs to that project (404 otherwise) | Required | 401 | 404 | Set or remove the owner override of one finding's priority |
| POST | `/v1/projects/{project_id}/github-intakes` | Signed-in account | Project belongs to the caller and is active | Required | 401 | 404 | Read a granted GitHub repository at a pinned commit into the project |
| POST | `/v1/projects/{project_id}/restore` | Signed-in account | Project belongs to the caller and is deleted, inside its restore window (410 after it, 404 once purged) | Required | 401 | 404 | Restore a deleted project inside its window |
| GET | `/v1/projects/{project_id}/scans` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | List scans |
| POST | `/v1/projects/{project_id}/scans` | Signed-in account | Project belongs to the caller and is active | Required | 401 | 404 | Queue a scan |
| GET | `/v1/projects/{project_id}/scans/{scan_id}` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | Scan state |
| POST | `/v1/projects/{project_id}/scans/{scan_id}/cancel` | Signed-in account | Project belongs to the caller and is active | Required | 401 | 404 | Cancel a scan |
| GET | `/v1/projects/{project_id}/scans/{scan_id}/evidence` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | Evidence for a run (cursor page) |
| GET | `/v1/projects/{project_id}/scans/{scan_id}/evidence/{evidence_id}` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | Evidence locator and digest |
| GET | `/v1/projects/{project_id}/scans/{scan_id}/export` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | JSON export of the stored report |
| GET | `/v1/projects/{project_id}/scans/{scan_id}/findings` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | Findings for a run |
| GET | `/v1/projects/{project_id}/scans/{scan_id}/findings/{finding_id}` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | One finding |
| GET | `/v1/projects/{project_id}/scans/{scan_id}/report` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | Stored report |
| GET | `/v1/projects/{project_id}/scans/{scan_id}/report.pdf` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | Stored report as a PDF |
| GET | `/v1/projects/{project_id}/scans/{scan_id}/status` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | Scan state and stages |
| POST | `/v1/projects/{project_id}/upload-intents` | Signed-in account | Project belongs to the caller and is active | Required | 401 | 404 | Open an upload intent |
| PUT | `/v1/projects/{project_id}/upload-intents/{intent_id}/content` | Signed-in account | Project belongs to the caller and is active | Required | 401 | 404 | Write upload bytes |
| GET | `/v1/session` | Signed-in account | - | - | 401 | - | Caller's account id and CSRF token |

### Rate limiting is shared through PostgreSQL

`tracex.security.rate_limit.PostgresRateLimiter` keeps the token buckets in the `rate_limit_buckets` table, one row
per action and key, updated by a single atomic statement. Every API process and instance sees the same buckets, so
running more than one of them does not multiply a limit. Each check runs in its own short transaction, so a request
that fails and rolls back still counts. The clock is the database's. If the database cannot be reached the request is
refused with `503 rate_limit_unavailable` instead of being let through. The decision, the alternative that was
rejected and the cost are recorded in ADR-016 ("Rate limiter").

The pre-session buckets key on the caller's address. `X-Forwarded-For` is believed only when the socket peer is one of
`TRACEX_TRUSTED_PROXIES`, which is empty by default and then ignores the header; `frontend/nginx.conf` writes `$remote_addr`
into that header, and `compose.yaml` names the edge network it puts nginx on so the local stack keys each client on its own
address. A deployment outside that file has to set the variable itself, and until it does, every client behind its proxy
shares one bucket.

### What this matrix does not cover

- **`HEAD` and `OPTIONS`.** No route registers them separately; `HEAD` is answered from `GET`, and there is no
  CORS middleware, so no automatic `OPTIONS` handler exists.
- **Roles and sharing.** An account is the only principal. There is no team, no sharing and no second role
  until Phase 6.2, so every check here is "does this belong to the caller", never "is this role allowed".
- **Rate limits per route.** Limits are per action (`login`, `register`, `password_reset`, `upload`, `scan`,
  `model_connection`, `mutation`), not per route. A route can be added without a new bucket.
- **Object storage.** Artifacts are reachable only through these routes. There is no signed URL and no route
  that takes an object key, so nothing in the store is addressable from outside.
- **The worker.** It has no HTTP surface; it claims jobs from the database with leases.
- **Routes that do not exist yet.** GitHub intake and every Phase 2 to Phase 6 route. When one is added, the drift check
  in this file's test fails until it has a row.

<!-- /generated: authorization-matrix -->

The coverage matrix below is generated from the engine and owned by the evidence work: its generator writes between
the two markers and nothing between them is edited by hand.

<!-- generated: coverage-matrix -->
## Coverage matrix

<!-- Generated by scripts/generate_coverage_matrix.py from the registry. Do not edit this section by hand: change the
     check's record, its rules or its fixtures, then run the script. `python scripts/generate_coverage_matrix.py --check`
     fails when this section and the registry disagree. -->

What the engine detects, in which language, with which tool, in which support state, and with which limitations.

The rows are the registry `load_registry()` builds and validates. It refuses a check whose rule, fixtures, weakness or
tool version is missing or disagrees with the record, so a row here is a validated declaration and not a proof that the
check finds anything: that is what the fixtures are for, and `backend/tests/test_fixture_suite.py` runs every positive and
clean fixture. A `supported` capability can back a finding that reaches `validated`; an `implemented` one cannot yet, and a
finding from it needs review (`docs/foundation/validation-ceiling.md`). The "Can validate" column is the validation
policy's own verdict on the record beside it, not this page's reading of the support state, so the page cannot promise
more than the policy that decides `validated` allows.

The Python code index reads Python's abstract syntax tree to record symbols, local imports and direct Flask and Django
route and handler links (`backend/src/tracex/modules/code_intelligence/python_index.py`).

### Summary

- 41 concepts, 56 capabilities, 5 supported capabilities.
- 56 checks over 41 weaknesses, using 5 tools.
- Support states: implemented 51, supported 5.
- Languages: any 2, dockerfile 1, javascript 8, json 7, python 34, text 6, toml 1, typescript 7.
- Ecosystems: npm 6, pypi 6, and 44 not tied to one ecosystem.
- Tools: gitleaks 2, internal-checks 10, osv-scanner 2, semgrep 41, trivy 1.

### Checks

| Check | Weakness | Languages | Frameworks | Tool | Support state | Can validate | Evidence required |
|---|---|---|---|---|---|---|---|
| CAP-WK-001-django-cookie-secure | WK-001 | python | django | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-001-express-session | WK-001 | javascript, typescript | express | semgrep 1.187.0 | supported | yes | file_and_line_locator |
| CAP-WK-001-flask-cookie-secure | WK-001 | python | flask | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-002-npm-lockfile | WK-002 | json | npm | osv-scanner 2.7.1 | implemented | no | lockfile_path_package_version_advisory_id |
| CAP-WK-002-pypi-lockfile | WK-002 | text, json, toml | pypi | osv-scanner 2.7.1 | supported | yes | lockfile_path_package_version_advisory_id |
| CAP-WK-003-npm-lifecycle-script | WK-003 | json | npm | internal-checks 3 | implemented | no | file_and_line_locator |
| CAP-WK-003-npm-unpinned-range | WK-003 | json | npm | internal-checks 3 | implemented | no | file_and_line_locator |
| CAP-WK-004-tls-verification-disabled | WK-004 | python | any | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-005-sql-built-from-strings | WK-005 | python | any | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-006-shell-command-from-strings | WK-006 | python, javascript | any | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-007-unsafe-deserialisation | WK-007 | python | any | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-008-weak-hash-for-password | WK-008 | python | any | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-009-jwt-signature-not-verified | WK-009 | python | any | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-010-predictable-temporary-file | WK-010 | python | any | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-011-xml-external-entities | WK-011 | python | any | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-012-committed-secret-key | WK-012 | python | any | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-013-allowed-hosts-wildcard | WK-013 | python | any | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-014-django-cookie-httponly | WK-014 | python | django | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-014-express-session-httponly | WK-014 | javascript, typescript | express | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-014-flask-cookie-httponly | WK-014 | python | flask | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-015-django-debug | WK-015 | python | django | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-015-errorhandler-unconditional | WK-015 | javascript, typescript | express | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-015-flask-debug | WK-015 | python | flask | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-016-cors-any-origin-credentials | WK-016 | javascript, typescript | express | semgrep 1.187.0 | supported | yes | file_and_line_locator |
| CAP-WK-016-django-cors | WK-016 | python | django | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-016-fastify-cors | WK-016 | javascript, typescript | fastify | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-016-flask-cors | WK-016 | python | flask | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-016-koa-cors | WK-016 | javascript, typescript | koa | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-016-nestjs-cors | WK-016 | javascript, typescript | nestjs | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-017-npm-non-registry-dependency | WK-017 | json | npm | internal-checks 3 | supported | yes | file_and_line_locator |
| CAP-WK-018-npm-insecure-lockfile-source | WK-018 | json | npm | internal-checks 3 | implemented | no | file_and_line_locator |
| CAP-WK-018-pypi-insecure-lockfile-source | WK-018 | text | pypi | internal-checks 3 | implemented | no | file_and_line_locator |
| CAP-WK-019-npm-insecure-npmrc | WK-019 | json | npm | internal-checks 3 | implemented | no | file_and_line_locator |
| CAP-WK-020-pypi-insecure-index-url | WK-020 | text | pypi | internal-checks 3 | implemented | no | file_and_line_locator |
| CAP-WK-021-pypi-install-hook | WK-021 | text | pypi | internal-checks 3 | implemented | no | file_and_line_locator |
| CAP-WK-022-pypi-unpinned-range | WK-022 | text | pypi | internal-checks 3 | implemented | no | file_and_line_locator |
| CAP-WK-023-pypi-non-registry-dependency | WK-023 | text | pypi | internal-checks 3 | implemented | no | file_and_line_locator |
| CAP-WK-024-dynamic-code-evaluation | WK-024 | python | any | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-025-aws-access-token | WK-025 | any | any | gitleaks 8.30.1 | supported | yes | secret_path_rule_and_line_never_the_value |
| CAP-WK-025-generic-api-key | WK-025 | any | any | gitleaks 8.30.1 | implemented | no | secret_path_rule_and_line_never_the_value |
| CAP-WK-026-dockerfile-root-user | WK-026 | dockerfile | docker | trivy 0.77.0 | implemented | no | file_and_line_locator |
| CAP-WK-027-world-writable-path | WK-027 | python | any | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-028-database-password-literal | WK-028 | python | any | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-029-template-from-a-value | WK-029 | python | any | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-030-html-marked-safe | WK-030 | python | any | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-031-csrf-protection-disabled | WK-031 | python | any | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-032-deprecated-tls-wrapper | WK-032 | python | any | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-033-server-bound-to-all-interfaces | WK-033 | python | any | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-034-redirect-to-request-value | WK-034 | python | any | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-035-weak-tls-protocol | WK-035 | python | any | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-036-assert-as-a-check | WK-036 | python | any | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-037-file-opened-from-request-value | WK-037 | python | any | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-038-sqlalchemy-text-from-a-value | WK-038 | python | any | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-039-flask-secret-key-literal | WK-039 | python | any | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-040-committed-basic-auth | WK-040 | python | any | semgrep 1.187.0 | implemented | no | file_and_line_locator |
| CAP-WK-041-template-autoescape-off | WK-041 | python | any | semgrep 1.187.0 | implemented | no | file_and_line_locator |

### Limitations

One entry per check, as its record states it. A limitation is what the check cannot see, not what it might miss: it is the sentence a report carries when that check is the only one that ran.

#### CAP-WK-001-django-cookie-secure

- Django SESSION_COOKIE_SECURE is explicitly False in a conventional settings file. Environment overrides are outside this check.
- Applicability is the settings file shape alone: a project that keeps a Django-shaped settings file without listing Django still gets this check, and its finding says so.

#### CAP-WK-001-express-session

- Only the literal secure: false setting is detected, inside a session(...) options object or in an options object declared in the same file and passed to session(config). Options built in another file or by a function, and the middleware imported under another name, are not detected.

#### CAP-WK-001-flask-cookie-secure

- Flask SESSION_COOKIE_SECURE is explicitly False on an app constructed in the same file. Computed settings are outside this check.

#### CAP-WK-002-npm-lockfile

- No limitation is recorded for this check.

#### CAP-WK-002-pypi-lockfile

- Uses exact versions from supported files and a pinned reviewed advisory database. No installed-environment inventory, live resolution or runtime reachability.
- A match does not establish runtime reachability, and only the 1,731 packages in the pinned PyPI snapshot are covered.

#### CAP-WK-003-npm-lifecycle-script

- No limitation is recorded for this check.

#### CAP-WK-003-npm-unpinned-range

- No limitation is recorded for this check.

#### CAP-WK-004-tls-verification-disabled

- Only a requests call that passes the literal verify=False keyword is detected. Verification turned off on a session object, or through a client other than requests, is outside this check.

#### CAP-WK-005-sql-built-from-strings

- Only a call named execute on a cursor-like object is read, and only when the statement is built in that call's own arguments. A statement built in a variable and passed in, or a driver that names the method differently, is outside this check.

#### CAP-WK-006-shell-command-from-strings

- Only subprocess calls that pass shell=True, os.system, and child_process exec and execSync are detected. A shell reached through another wrapper, or a command built in a variable before the call, is outside this check.

#### CAP-WK-007-unsafe-deserialisation

- Only yaml.load without a safe loader and pickle.loads are detected. Another unsafe loader, or a deserialiser reached through an alias, is outside this check.

#### CAP-WK-008-weak-hash-for-password

- Only a hashlib md5 or sha1 call is detected, and a call to either is reported whether or not the value is a password. A password hashed through another library or wrapped in a helper is outside this check.

#### CAP-WK-009-jwt-signature-not-verified

- Only a decode call that passes verify=False or an options mapping with verify_signature set to False is detected. A token whose payload is read without a decode call, or verification skipped inside a wrapper, is outside this check.

#### CAP-WK-010-predictable-temporary-file

- Only a tempfile.mktemp call is detected. A name built by hand in a temporary directory, or a reservation made through another library, is outside this check.

#### CAP-WK-011-xml-external-entities

- Only an XMLParser built with resolve_entities or load_dtd set to True is detected. A parser configured elsewhere, or a standard-library parser left at its own default, is outside this check.

#### CAP-WK-012-committed-secret-key

- Only a SECRET_KEY assigned a string literal in a settings-shaped file is detected. A key committed in a .env file, in another variable name, or composed from parts is outside this check.

#### CAP-WK-013-allowed-hosts-wildcard

- Only an ALLOWED_HOSTS list that contains the wildcard entry in a settings-shaped file is detected. A wildcard appended at runtime, or a framework other than the one whose settings shape this reads, is outside this check.

#### CAP-WK-014-django-cookie-httponly

- Django SESSION_COOKIE_HTTPONLY is explicitly False in a conventional settings file. Environment overrides are outside this check.
- Applicability is the settings file shape alone: a project that keeps a Django-shaped settings file without listing Django still gets this check, and its finding says so.

#### CAP-WK-014-express-session-httponly

- Only the literal httpOnly: false setting is detected, inside a session(...) options object or in an options object declared in the same file and passed to session(config). Options built in another file or by a function, and the middleware imported under another name, are not detected.

#### CAP-WK-014-flask-cookie-httponly

- Flask SESSION_COOKIE_HTTPONLY is explicitly False on an app constructed in the same file. Computed settings are outside this check.

#### CAP-WK-015-django-debug

- Django DEBUG is explicitly True in a conventional settings file. Which settings module production loads is outside this check.
- Applicability is the settings file shape alone: a project that keeps a Django-shaped settings file without listing Django still gets this check, and its finding says so.

#### CAP-WK-015-errorhandler-unconditional

- Detection needs errorhandler imported in the same file as the app.use call, with require, a default import or a namespace import (import * as name).

#### CAP-WK-015-flask-debug

- A Flask app starts its development server with debug explicitly enabled. Deployment configuration is outside this check.

#### CAP-WK-016-cors-any-origin-credentials

- Only the literal origin: true with credentials: true is detected, inside one cors(...) call or in an options object declared in the same file and passed to cors(options). Options built elsewhere, in another file or by a function, and compiled output such as (0, cors_1.default)(...) are not detected.

#### CAP-WK-016-django-cors

- Django CORS settings allow every origin and credentials in the same settings file. Middleware installation and environment overrides are outside this check.
- Applicability is the settings file shape alone: a project that keeps a Django-shaped settings file without listing Django still gets this check, and its finding says so.

#### CAP-WK-016-fastify-cors

- The Fastify CORS plugin reflects any origin with credentials in a direct registration. Imported or computed options are outside this check.

#### CAP-WK-016-flask-cors

- Flask-CORS allows all origins with credentialed requests in a direct CORS configuration. Dynamic options are outside this check.

#### CAP-WK-016-koa-cors

- Koa CORS enables credentials without an explicit origin allowlist, so it can reflect the request origin.

#### CAP-WK-016-nestjs-cors

- A NestJS application reflects any origin with credentials in a direct enableCors call. Adapter overrides and dynamic options are outside this check.

#### CAP-WK-017-npm-non-registry-dependency

- Only package.json dependency specs are read; a lockfile that resolves a registry name to a git source is not.

#### CAP-WK-018-npm-insecure-lockfile-source

- Reads resolved and tarball fields line by line; it does not parse the lockfile, so a source URL built another way is not seen.

#### CAP-WK-018-pypi-insecure-lockfile-source

- Only a url, resolved or tarball field is read.
- A requirements file's pinned artifact URL is read by the index check, not this one.

#### CAP-WK-019-npm-insecure-npmrc

- Only .npmrc files inside the snapshot are read, not user or global npm configuration. Credentials in .npmrc are not reported here (secret findings are deferred, ADR-025).

#### CAP-WK-020-pypi-insecure-index-url

- Only a repository's own pip.conf, pip.ini and requirements files are read, not a developer's or CI's global pip configuration.

#### CAP-WK-021-pypi-install-hook

- Only a cmdclass hook is reported. A build backend named in pyproject.toml is not read as a hook.

#### CAP-WK-022-pypi-unpinned-range

- A range such as '>=2' or '~=2.0' is not flagged; only a requirement with no version specifier at all.
- setup.py install_requires is not read.

#### CAP-WK-023-pypi-non-registry-dependency

- A VCS or path source is sometimes intended. It is a prompt for review, not proof of a problem.
- setup.py install_requires is not read.

#### CAP-WK-024-dynamic-code-evaluation

- Only a direct call to eval is detected. exec, compile and a call reached through an alias are outside this check, and a constant expression passed to eval is reported like any other.

#### CAP-WK-025-aws-access-token

- Only the aws-access-token rule's findings are published. Gitleaks runs its whole default ruleset over the uploaded tree, so a secret any other rule finds is not a finding: a committed private key is counted and named in the report's limitations, the run is reported as partial, and nothing about it is reviewed.
- The scan reads the uploaded tree, not its history (gitleaks runs with --no-git), so a credential removed from the tree before upload is not seen.

#### CAP-WK-025-generic-api-key

- Only the generic-api-key rule's findings are published. Gitleaks runs its whole default ruleset over the uploaded tree, so a secret any other rule finds is not a finding: a committed private key is counted and named in the report's limitations, the run is reported as partial, and nothing about it is reviewed.
- The scan reads the uploaded tree, not its history (gitleaks runs with --no-git), so a credential removed from the tree before upload is not seen.

#### CAP-WK-026-dockerfile-root-user

- The scan reports HIGH and CRITICAL findings only, so a MEDIUM or LOW Dockerfile misconfiguration never reaches the normaliser and is not counted.
- The check applies only when the snapshot holds a file named exactly Dockerfile. A Dockerfile under another name (a Containerfile, a Dockerfile.prod) is not checked: the check reports not applicable and trivy does not run, so a root user in such a file is neither reported nor counted.

#### CAP-WK-027-world-writable-path

- Only an os.chmod call whose mode argument is the literal 0o777 or 511 is detected. A mode computed from a variable, or a permission widened through a directory creation flag, is outside this check.

#### CAP-WK-028-database-password-literal

- Only a PASSWORD key assigned a string literal inside a settings-shaped file is detected. A password held in a URL, under another key name, or in a file this check does not read is outside it.

#### CAP-WK-029-template-from-a-value

- Only a template compiled from a string at run time is detected. A template name built from a value, which is a different defect, is outside this check.

#### CAP-WK-030-html-marked-safe

- Only a direct mark_safe call is detected. Markup marked safe through another helper, or a template filter that does the same thing, is outside this check.

#### CAP-WK-031-csrf-protection-disabled

- Only a view decorated with csrf_exempt is detected. Protection disabled in middleware or in a settings file is outside this check.

#### CAP-WK-032-deprecated-tls-wrapper

- Only a call to ssl.wrap_socket is detected. A context built by hand and configured to skip verification is a different shape and is outside this check.

#### CAP-WK-033-server-bound-to-all-interfaces

- Only a run call that passes the literal 0.0.0.0 as host is detected. A bind address taken from configuration, or a server started by another entry point, is outside this check.

#### CAP-WK-034-redirect-to-request-value

- Only a redirect whose target is read straight out of the request arguments is detected. A target read into a variable first, or a redirect helper from another framework, is outside this check.

#### CAP-WK-035-weak-tls-protocol

- Only a context built on one of the obsolete protocol constants is detected. A minimum version lowered on an existing context is a different shape and is outside this check.

#### CAP-WK-036-assert-as-a-check

- Only a bare assert statement is detected, and an assert that checks a test expectation is reported like any other. A check made through a helper that raises is outside this check.

#### CAP-WK-037-file-opened-from-request-value

- Only an open call whose path argument is read straight out of the request is detected. A path read into a variable first, or a file served through a framework helper, is outside this check.

#### CAP-WK-038-sqlalchemy-text-from-a-value

- Only a text call whose argument is built in that call is detected. A statement built elsewhere and passed to text is outside this check.

#### CAP-WK-039-flask-secret-key-literal

- Only a secret_key assigned a string literal on an application object, or the same literal written into its config mapping, is detected. A key set from another attribute or assembled from parts is outside this check.

#### CAP-WK-040-committed-basic-auth

- Only an auth argument whose username and password are both string literals in the same call is detected. A credential assembled from parts, or passed through a session object, is outside this check.

#### CAP-WK-041-template-autoescape-off

- Only an environment built with the literal autoescape=False keyword is detected. Autoescaping turned off per template, or by a framework setting elsewhere, is outside this check.

<!-- /generated: coverage-matrix -->

## Tool and capability coverage

The current registry is in `catalog/checks/`, one folder per check. In addition to Express and npm, it contains a PyPI advisory check
for exact versions, Flask and Django checks for explicit Secure, HttpOnly, debug and CORS settings, and one
credentialed CORS check each for Fastify, NestJS and Koa. These additions are `implemented` and findings based on
them require review. The Python code index uses Python's AST to record symbols, local imports and direct
Flask/Django route and handler links. The rules check literal configuration, with no dynamic settings evaluation.
Each capability describes its inputs, exact limits and positive and clean fixtures. The remaining sections record
the original capability inventory.

Snapshot definitions below are literal source metadata. Registry states reflect the current capability manifests. Presence of a definition is not proof of functional coverage.

### CAP-WK-001-express-session

```json
{
  "id": "CAP-WK-001-express-session",
  "version": "1",
  "weakness_id": "WK-001",
  "languages": [
    "javascript",
    "typescript"
  ],
  "frameworks": [
    "express"
  ],
  "tool_id": "semgrep",
  "tool_version": "1.187.0",
  "rule_id": "tracex.wk-001.session-cookie-secure-false",
  "applicability": {
    "requires_languages": [
      "javascript",
      "typescript"
    ],
    "requires_any_file_matching": [
      "*.js",
      "*.mjs",
      "*.cjs",
      "*.jsx",
      "*.ts",
      "*.tsx"
    ],
    "requires_any_dependency": [
      "express-session"
    ]
  },
  "support_state": "implemented",
  "evidence_requirements": [
    "file_and_line_locator"
  ],
  "fixtures": {
    "positive": "fixtures/positive",
    "clean": "fixtures/clean"
  },
  "limitations": [
    "Only the literal secure: false setting is detected, inside a session(...) options object or in an options object declared in the same file and passed to session(config). Options built in another file or by a function, and the middleware imported under another name, are not detected."
  ]
}
```

### CAP-WK-002-npm-lockfile

```json
{
  "id": "CAP-WK-002-npm-lockfile",
  "weakness_id": "WK-002",
  "languages": [
    "json"
  ],
  "frameworks": [
    "npm"
  ],
  "tool_id": "osv-scanner",
  "rule_id": "osv.npm.advisory-match",
  "applicability": {
    "requires_any_file_named": [
      "package-lock.json",
      "npm-shrinkwrap.json",
      "yarn.lock",
      "pnpm-lock.yaml"
    ],
    "when_missing": {
      "state": "skipped",
      "reason": "no supported lockfile found, so the dependency task was skipped"
    }
  },
  "support_state": "implemented",
  "evidence_requirements": [
    "lockfile_path_package_version_advisory_id"
  ],
  "fixtures": {
    "positive": "fixtures/positive",
    "clean": "fixtures/clean",
    "no_lockfile": "fixtures/no_lockfile"
  },
  "version": "1",
  "tool_version": "2.7.1"
}
```

### CAP-WK-003-npm-lifecycle-script

```json
{
  "id": "CAP-WK-003-npm-lifecycle-script",
  "weakness_id": "WK-003",
  "languages": [
    "json"
  ],
  "frameworks": [
    "npm"
  ],
  "tool_id": "internal-checks",
  "rule_id": "ic.npm.lifecycle-script",
  "applicability": {
    "requires_any_file_named": [
      "package.json"
    ],
    "not_applicable_reason": "no package.json in the snapshot"
  },
  "support_state": "implemented",
  "evidence_requirements": [
    "file_and_line_locator"
  ],
  "fixtures": {
    "positive": "fixtures/positive",
    "clean": "fixtures/clean"
  },
  "version": "1",
  "tool_version": "2"
}
```

### CAP-WK-003-npm-unpinned-range

```json
{
  "id": "CAP-WK-003-npm-unpinned-range",
  "weakness_id": "WK-003",
  "languages": [
    "json"
  ],
  "frameworks": [
    "npm"
  ],
  "tool_id": "internal-checks",
  "rule_id": "ic.npm.unpinned-dependency-range",
  "applicability": {
    "requires_any_file_named": [
      "package.json"
    ],
    "not_applicable_reason": "no package.json in the snapshot"
  },
  "support_state": "implemented",
  "evidence_requirements": [
    "file_and_line_locator"
  ],
  "fixtures": {
    "positive": "fixtures/positive",
    "clean": "fixtures/clean"
  },
  "version": "1",
  "tool_version": "2"
}
```

### CAP-WK-014-express-session-httponly

```json
{
  "id": "CAP-WK-014-express-session-httponly",
  "version": "1",
  "weakness_id": "WK-014",
  "languages": [
    "javascript",
    "typescript"
  ],
  "frameworks": [
    "express"
  ],
  "tool_id": "semgrep",
  "tool_version": "1.187.0",
  "rule_id": "tracex.wk-014.session-cookie-httponly-false",
  "applicability": {
    "requires_languages": [
      "javascript",
      "typescript"
    ],
    "requires_any_file_matching": [
      "*.js",
      "*.mjs",
      "*.cjs",
      "*.jsx",
      "*.ts",
      "*.tsx"
    ],
    "requires_any_dependency": [
      "express-session"
    ]
  },
  "support_state": "implemented",
  "evidence_requirements": [
    "file_and_line_locator"
  ],
  "fixtures": {
    "positive": "fixtures/positive",
    "clean": "fixtures/clean"
  },
  "limitations": [
    "Only the literal httpOnly: false setting is detected, inside a session(...) options object or in an options object declared in the same file and passed to session(config). Options built in another file or by a function, and the middleware imported under another name, are not detected."
  ]
}
```

### CAP-WK-015-errorhandler-unconditional

```json
{
  "id": "CAP-WK-015-errorhandler-unconditional",
  "version": "1",
  "weakness_id": "WK-015",
  "languages": [
    "javascript",
    "typescript"
  ],
  "frameworks": [
    "express"
  ],
  "tool_id": "semgrep",
  "tool_version": "1.187.0",
  "rule_id": "tracex.wk-015.errorhandler-unconditional",
  "applicability": {
    "requires_languages": [
      "javascript",
      "typescript"
    ],
    "requires_any_file_matching": [
      "*.js",
      "*.mjs",
      "*.cjs",
      "*.jsx",
      "*.ts",
      "*.tsx"
    ],
    "requires_any_dependency": [
      "errorhandler"
    ]
  },
  "support_state": "implemented",
  "evidence_requirements": [
    "file_and_line_locator"
  ],
  "fixtures": {
    "positive": "fixtures/positive",
    "clean": "fixtures/clean"
  },
  "limitations": [
    "Detection needs errorhandler imported in the same file as the app.use call, with require, a default import or a namespace import (import * as name)."
  ]
}
```

### CAP-WK-016-cors-any-origin-credentials

```json
{
  "id": "CAP-WK-016-cors-any-origin-credentials",
  "version": "1",
  "weakness_id": "WK-016",
  "languages": [
    "javascript",
    "typescript"
  ],
  "frameworks": [
    "express"
  ],
  "tool_id": "semgrep",
  "tool_version": "1.187.0",
  "rule_id": "tracex.wk-016.cors-any-origin-with-credentials",
  "applicability": {
    "requires_languages": [
      "javascript",
      "typescript"
    ],
    "requires_any_file_matching": [
      "*.js",
      "*.mjs",
      "*.cjs",
      "*.jsx",
      "*.ts",
      "*.tsx"
    ],
    "requires_any_dependency": [
      "cors"
    ]
  },
  "support_state": "supported",
  "evidence_requirements": [
    "file_and_line_locator"
  ],
  "fixtures": {
    "positive": "fixtures/positive",
    "clean": "fixtures/clean"
  },
  "limitations": [
    "Only the literal origin: true with credentials: true is detected, inside one cors(...) call or in an options object declared in the same file and passed to cors(options). Options built elsewhere, in another file or by a function, and compiled output such as (0, cors_1.default)(...) are not detected."
  ]
}
```

### CAP-WK-017-npm-non-registry-dependency

```json
{
  "id": "CAP-WK-017-npm-non-registry-dependency",
  "weakness_id": "WK-017",
  "languages": [
    "json"
  ],
  "frameworks": [
    "npm"
  ],
  "tool_id": "internal-checks",
  "rule_id": "ic.npm.non-registry-dependency",
  "applicability": {
    "requires_any_file_named": [
      "package.json"
    ],
    "not_applicable_reason": "no package.json in the snapshot"
  },
  "support_state": "supported",
  "evidence_requirements": [
    "file_and_line_locator"
  ],
  "fixtures": {
    "positive": "fixtures/positive",
    "clean": "fixtures/clean"
  },
  "version": "1",
  "tool_version": "2",
  "limitations": [
    "Only package.json dependency specs are read; a lockfile that resolves a registry name to a git source is not."
  ]
}
```

### CAP-WK-018-npm-insecure-lockfile-source

```json
{
  "id": "CAP-WK-018-npm-insecure-lockfile-source",
  "weakness_id": "WK-018",
  "languages": [
    "json"
  ],
  "frameworks": [
    "npm"
  ],
  "tool_id": "internal-checks",
  "rule_id": "ic.npm.insecure-lockfile-source",
  "applicability": {
    "requires_any_file_named": [
      "package-lock.json",
      "npm-shrinkwrap.json",
      "yarn.lock",
      "pnpm-lock.yaml"
    ],
    "not_applicable_reason": "no lockfile in the snapshot"
  },
  "support_state": "implemented",
  "evidence_requirements": [
    "file_and_line_locator"
  ],
  "fixtures": {
    "positive": "fixtures/positive",
    "clean": "fixtures/clean"
  },
  "version": "1",
  "tool_version": "2",
  "limitations": [
    "Reads resolved and tarball fields line by line; it does not parse the lockfile, so a source URL built another way is not seen."
  ]
}
```

### CAP-WK-019-npm-insecure-npmrc

```json
{
  "id": "CAP-WK-019-npm-insecure-npmrc",
  "weakness_id": "WK-019",
  "languages": [
    "json"
  ],
  "frameworks": [
    "npm"
  ],
  "tool_id": "internal-checks",
  "rule_id": "ic.npm.insecure-npmrc",
  "applicability": {
    "requires_any_file_named": [
      ".npmrc"
    ],
    "not_applicable_reason": "no .npmrc in the snapshot"
  },
  "support_state": "implemented",
  "evidence_requirements": [
    "file_and_line_locator"
  ],
  "fixtures": {
    "positive": "fixtures/positive",
    "clean": "fixtures/clean"
  },
  "version": "1",
  "tool_version": "2",
  "limitations": [
    "Only .npmrc files inside the snapshot are read, not user or global npm configuration. Credentials in .npmrc are not reported here (secret findings are Phase 6 work under X1, ADR-025)."
  ]
}
```

### internal-checks

```json
{
  "id": "internal-checks",
  "name": "TraceX internal reviewed checks (TOOL-003)",
  "version": "2",
  "license": "TraceX-authored",
  "profile": "static-offline",
  "argv": [
    "/usr/bin/python3",
    "/work/checks/internal_checks.py",
    "/work/src",
    "/work/out/internal-checks.json"
  ],
  "ok_exit_codes": [
    0
  ],
  "output_file": "internal-checks.json",
  "extra_ro_binds": [
    [
      "sandbox/checks/internal_checks.py",
      "/work/checks/internal_checks.py"
    ]
  ],
  "builtin_rules": {
    "ic.npm.lifecycle-script": "WK-003",
    "ic.npm.unpinned-dependency-range": "WK-003",
    "ic.npm.non-registry-dependency": "WK-017",
    "ic.npm.insecure-lockfile-source": "WK-018",
    "ic.npm.insecure-npmrc": "WK-019"
  },
  "notes": "Deterministic, standard-library-only reads of package.json, lockfiles and .npmrc. Never executes anything from the scanned source. Version 2 adds three checks (WK-017, WK-018, WK-019)."
}
```

### osv-scanner

```json
{
  "id": "osv-scanner",
  "name": "OSV-Scanner (offline lockfile matching)",
  "version": "2.7.1",
  "license": "Apache-2.0",
  "profile": "static-offline",
  "argv": [
    "{tool_root}/bin/osv-scanner",
    "scan",
    "source",
    "--offline",
    "--format",
    "json",
    "--all-packages",
    "--output-file",
    "/work/out/osv.json",
    "--verbosity",
    "error",
    "-r",
    "/work/src"
  ],
  "ok_exit_codes": [
    0,
    1
  ],
  "output_file": "osv.json",
  "fixed_env": {
    "OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY": "/work/db"
  },
  "extra_ro_binds": [
    [
      "catalog/advisories/osv-snapshot",
      "/work/db"
    ]
  ],
  "builtin_rules": {
    "osv.npm.advisory-match": "WK-002"
  },
  "accepted_lockfiles": [
    "package-lock.json",
    "npm-shrinkwrap.json",
    "yarn.lock",
    "pnpm-lock.yaml"
  ],
  "notes": "--offline reads only the pinned advisory snapshot bound at /work/db and sends nothing anywhere (verified on osv-scanner 2.7.1 inside a network-less namespace). Exit 1 means vulnerabilities were found. A snapshot with no supported lockfile is skipped by the dispatcher before the tool runs."
}
```

### semgrep

```json
{
  "id": "semgrep",
  "name": "Semgrep Community Edition",
  "version": "1.187.0",
  "license": "LGPL-2.1 (engine); rules in this repository are TraceX-authored",
  "profile": "static-offline",
  "argv": [
    "{tool_root}/bin/semgrep",
    "scan",
    "--config",
    "/work/rules",
    "--json",
    "--output",
    "/work/out/semgrep.json",
    "--metrics=off",
    "--disable-version-check",
    "--no-git-ignore",
    "--disable-nosem",
    "--timeout",
    "20",
    "{targets}"
  ],
  "ok_exit_codes": [
    0,
    1
  ],
  "output_file": "semgrep.json",
  "notes": "Registry configs, uploaded configs and network are impossible: only /work/rules is read and the sandbox has no network. Targets are named file by file, so a .semgrepignore, .gitignore or the scanner's default ignore list inside the uploaded repository cannot hide a file. --disable-nosem keeps in-source nosemgrep comments from suppressing findings.",
  "target_mode": "explicit_files"
}
```

The secrets check is the first capability that reads a whole source tree instead of named files: the tool is
started on the extracted snapshot with no target list, because naming the files would make the caller the
authority on where a secret can be. A finding names the path, the rule and the line range; the matched value,
the matched line and the commit author never leave the sandbox.

<!-- record-blocks: current -->

### CAP-WK-025-aws-access-token

```json
{
  "id": "CAP-WK-025-aws-access-token",
  "version": "1",
  "weakness_id": "WK-025",
  "languages": [
    "any"
  ],
  "frameworks": [
    "any"
  ],
  "tool_id": "gitleaks",
  "tool_version": "8.30.1",
  "rules": {
    "gitleaks.toml": "sha256:606433a837da8b45b3bcf0946e43c4c2da8191c9c2ddc00075caccf45c5bc62e"
  },
  "rule_id": "gitleaks.aws-access-token",
  "applicability": {
    "when_missing": {
      "state": "skipped",
      "reason": "the uploaded source has no files to scan"
    }
  },
  "support_state": "supported",
  "evidence_requirements": [
    "secret_path_rule_and_line_never_the_value"
  ],
  "fixtures": {
    "positive": "fixtures/positive",
    "clean": "fixtures/clean",
    "partial": "fixtures/partial",
    "fixed": "fixtures/fixed",
    "near_miss": "fixtures/near_miss"
  },
  "limitations": [
    "Only the aws-access-token rule's findings are published. Gitleaks runs its whole default ruleset over the uploaded tree, so a secret any other rule finds is not a finding: a committed private key is counted and named in the report's limitations, the run is reported as partial, and nothing about it is reviewed.",
    "The scan reads the uploaded tree, not its history (gitleaks runs with --no-git), so a credential removed from the tree before upload is not seen."
  ]
}
```

### CAP-WK-025-generic-api-key

```json
{
  "id": "CAP-WK-025-generic-api-key",
  "version": "1",
  "weakness_id": "WK-025",
  "languages": [
    "any"
  ],
  "frameworks": [
    "any"
  ],
  "tool_id": "gitleaks",
  "tool_version": "8.30.1",
  "rules": {
    "gitleaks.toml": "sha256:606433a837da8b45b3bcf0946e43c4c2da8191c9c2ddc00075caccf45c5bc62e"
  },
  "rule_id": "gitleaks.generic-api-key",
  "applicability": {
    "when_missing": {
      "state": "skipped",
      "reason": "the uploaded source has no files to scan"
    }
  },
  "support_state": "implemented",
  "evidence_requirements": [
    "secret_path_rule_and_line_never_the_value"
  ],
  "fixtures": {
    "positive": "fixtures/positive",
    "clean": "fixtures/clean"
  },
  "limitations": [
    "Only the generic-api-key rule's findings are published. Gitleaks runs its whole default ruleset over the uploaded tree, so a secret any other rule finds is not a finding: a committed private key is counted and named in the report's limitations, the run is reported as partial, and nothing about it is reviewed.",
    "The scan reads the uploaded tree, not its history (gitleaks runs with --no-git), so a credential removed from the tree before upload is not seen."
  ]
}
```

The misconfiguration check runs when the snapshot holds a file named exactly `Dockerfile`, and reads it with the
same Trivy binary the image scan job uses; a Dockerfile under another name is not checked, and the check reports
not applicable. It is scoped to misconfiguration: the vulnerability scanner needs a database the sandbox cannot
fetch, and the image scan job owns that. Trivy's bundled checks are its own, so only the check a capability
ships becomes a finding. The rest are not published, and they are not silent either: the run's limitations say
how many findings fell outside registered capabilities and which check ids they were, count and ids only, and
the run is reported as partial rather than complete.

### CAP-WK-026-dockerfile-root-user

```json
{
  "id": "CAP-WK-026-dockerfile-root-user",
  "version": "1",
  "weakness_id": "WK-026",
  "languages": [
    "dockerfile"
  ],
  "frameworks": [
    "docker"
  ],
  "tool_id": "trivy",
  "tool_version": "0.77.0",
  "rules": {
    ".trivyignore": "sha256:de75bd01df90d1d476bf0352ae58d298153af079ba27b08ae3eb16c75b2081d0"
  },
  "rule_id": "trivy.dockerfile-root-user",
  "applicability": {
    "requires_any_file_named": [
      "Dockerfile"
    ],
    "not_applicable_reason": "no Dockerfile in the snapshot"
  },
  "support_state": "implemented",
  "evidence_requirements": [
    "file_and_line_locator"
  ],
  "fixtures": {
    "positive": "fixtures/positive",
    "clean": "fixtures/clean",
    "unmapped": "fixtures/unmapped"
  },
  "limitations": [
    "The scan reports HIGH and CRITICAL findings only, so a MEDIUM or LOW Dockerfile misconfiguration never reaches the normaliser and is not counted.",
    "The check applies only when the snapshot holds a file named exactly Dockerfile. A Dockerfile under another name (a Containerfile, a Dockerfile.prod) is not checked: the check reports not applicable and trivy does not run, so a root user in such a file is neither reported nor counted."
  ]
}
```

<!-- /record-blocks: current -->

## Hybrid integration

ZIP/GitHub snapshot → inventory/index → deterministic planner → applicable static tools → observations/evidence → scoped specialists → conditional review → validation, identity and risk → persisted report. The deterministic-only path remains available. The model cannot replace authorization, evidence checks or scope enforcement.

Test with a source fixture and npm lockfile that activate both specialists, valid structured reviewer output, then verify persisted activity, evidence links, one report and truthful coverage. Also inject malformed responses, rate limits, recoverable tool failure and cancellation; preserve valid results where safe and report exclusions. These are functional scenarios to run, not claimed results. See [project status](status.md).

## Deploying it: three notes the matrices above do not cover

The authorization matrix and the coverage matrix are generated from the routes and the check registry, so they say what a
route allows and what a check proves, and nothing about how a deployment's own shape changes either. Three findings from
the stage-1 re-read of the auth and identity path belong here. The instructions for each are in
[operations](operations.md), under "Deployment notes".

- **The caller's address.** uvicorn rewrites `request.client` from `X-Forwarded-For` when its socket peer is loopback,
  before `client_key` reads it. A deployment behind a same-host proxy therefore has to start uvicorn with
  `--no-proxy-headers`, or the per-caller rate limits key on an address the caller chose. The compose stack here is not
  exposed: nginx is a separate container on the network `TRACEX_TRUSTED_PROXIES` names.
- **Registration enumerates.** `/auth/register` answers `409 email_taken` for an address that exists, while login and
  password reset do not. Accepted as a signup tradeoff, and ADR-049 already records it as an existing channel.
- **Password reset is a timing oracle.** The body is the same for a known and an unknown address; the work is not, since
  only the known path writes a token and an audit row. Accepted and recorded with that reason.

None of the three is a code change, and none weakens a row above: the first is a deployment prerequisite, and the other
two are answers the product chose to give.
