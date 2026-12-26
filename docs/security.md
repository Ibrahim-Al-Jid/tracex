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
| GET | `/v1/projects/{project_id}/artifact-links` | Signed-in account | Project belongs to the caller (404 otherwise, the same answer a missing id gets) | - | 401 | 404 | List the links recorded in the project, one page at a time |
| POST | `/v1/projects/{project_id}/artifact-links` | Signed-in account | Project belongs to the caller and both artifact versions belong to that project (404 for the project, 422 for a side that is absent, superseded or the same version twice) | Required | 401 | 404 | Record that one artifact version refers to another, verified against both stored digests |
| GET | `/v1/projects/{project_id}/artifacts` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | List artifact versions |
| POST | `/v1/projects/{project_id}/artifacts/finalize` | Signed-in account | Project belongs to the caller and is active | Required | 401 | 404 | Validate and record the artifact |
| GET | `/v1/projects/{project_id}/artifacts/{artifact_version_id}/inventory` | Signed-in account | Project belongs to the caller and the artifact version belongs to that project (404 otherwise) | - | 401 | 404 | Read the file inventory a scan stored for one artifact version |
| GET | `/v1/projects/{project_id}/assets` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | List assets |
| POST | `/v1/projects/{project_id}/assets` | Signed-in account | Project belongs to the caller and is active | Required | 401 | 404 | Register a source asset |
| PATCH | `/v1/projects/{project_id}/assets/{asset_id}` | Signed-in account | Project belongs to the caller and is active | Required | 401 | 404 | Declare an asset's exposure and business criticality |
| POST | `/v1/projects/{project_id}/assets/{asset_id}/contracts` | Signed-in account | Project belongs to the caller and the asset belongs to that project (404 otherwise) | Required | 401 | 404 | Store an OpenAPI document as an artifact version of kind openapi |
| GET | `/v1/projects/{project_id}/assets/{asset_id}/observations` | Signed-in account | Project belongs to the caller and the asset belongs to that project (404 otherwise) | - | 401 | 404 | List the observations imported against one asset, one page at a time |
| POST | `/v1/projects/{project_id}/assets/{asset_id}/observations` | Signed-in account | Project belongs to the caller and the asset belongs to that project (404 otherwise) | Required | 401 | 404 | Import an observation as rows on the natural key: one row per record, all or none |
| GET | `/v1/projects/{project_id}/assets/{asset_id}/policies` | Signed-in account | Project belongs to the caller and the asset belongs to that project (404 otherwise) | - | 401 | 404 | List the policy versions stored against one asset, one page at a time |
| POST | `/v1/projects/{project_id}/assets/{asset_id}/policies` | Signed-in account | Project belongs to the caller and the asset belongs to that project (404 otherwise) | Required | 401 | 404 | Store an internal policy as an artifact version of kind policy |
| PUT | `/v1/projects/{project_id}/findings/{finding_id}/disposition` | Signed-in account | Project belongs to the caller and the finding belongs to that project (404 otherwise) | Required | 401 | 404 | Record the owner's decision about one finding: false positive, accepted risk, fixed, or open again |
| PUT | `/v1/projects/{project_id}/findings/{finding_id}/override` | Signed-in account | Project belongs to the caller and the finding belongs to that project (404 otherwise) | Required | 401 | 404 | Set or remove the owner override of one finding's priority |
| POST | `/v1/projects/{project_id}/github-intakes` | Signed-in account | Project belongs to the caller and is active | Required | 401 | 404 | Read a granted GitHub repository at a pinned commit into the project |
| POST | `/v1/projects/{project_id}/restore` | Signed-in account | Project belongs to the caller and is deleted, inside its restore window (410 after it, 404 once purged) | Required | 401 | 404 | Restore a deleted project inside its window |
| GET | `/v1/projects/{project_id}/scans` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | List scans |
| POST | `/v1/projects/{project_id}/scans` | Signed-in account | Project belongs to the caller and is active | Required | 401 | 404 | Queue a scan |
| POST | `/v1/projects/{project_id}/scans/{scan_id}/cancel` | Signed-in account | Project belongs to the caller and is active | Required | 401 | 404 | Cancel a scan |
| GET | `/v1/projects/{project_id}/scans/{scan_id}/evidence` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | Evidence for a run (cursor page) |
| GET | `/v1/projects/{project_id}/scans/{scan_id}/evidence/{evidence_id}` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | Evidence locator and digest |
| GET | `/v1/projects/{project_id}/scans/{scan_id}/export` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | JSON export of the stored report |
| GET | `/v1/projects/{project_id}/scans/{scan_id}/findings` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | Findings for a run |
| GET | `/v1/projects/{project_id}/scans/{scan_id}/findings/{finding_id}` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | One finding |
| GET | `/v1/projects/{project_id}/scans/{scan_id}/report` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | Stored report |
| GET | `/v1/projects/{project_id}/scans/{scan_id}/report.pdf` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | Stored report as a PDF |
| GET | `/v1/projects/{project_id}/scans/{scan_id}/report.sarif` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | SARIF export of the stored report |
| GET | `/v1/projects/{project_id}/scans/{scan_id}/status` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | Scan state and stages |
| GET | `/v1/projects/{project_id}/scans/{scan_id}/tools` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | The tools a review ran |
| GET | `/v1/projects/{project_id}/scans/{scan_id}/tools/{tool_run_id}/output` | Signed-in account | Project belongs to the caller and is active | - | 401 | 404 | What one tool reported, while its retention window lasts |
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
- **Roles and sharing.** An account is the only principal. There is no team, no sharing and no second role: team roles
  and a role matrix were withdrawn by the owner on 12 December 2026
  ([record](records/2026-12-12-team-roles-ended.md)), so every check here is "does this belong to the caller", never "is
  this role allowed".
- **Rate limits per route.** Limits are per action (`login`, `register`, `password_reset`, `upload`, `scan`,
  `model_connection`, `mutation`), not per route. A route can be added without a new bucket.
- **Object storage.** Artifacts are reachable only through these routes. There is no signed URL and no route
  that takes an object key, so nothing in the store is addressable from outside.
- **The worker.** It has no HTTP surface; it claims jobs from the database with leases.
- **Routes that do not exist yet.** Every Phase 4 route: patch preview and draft pull requests. When one is
  added, the drift check in this file's test fails until it has a row.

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
finding from it needs review (`docs/records/validation-ceiling.md`).

The Python code index reads Python's abstract syntax tree to record symbols, local imports and direct Flask and Django
route and handler links (`backend/src/tracex/modules/code_intelligence/python_index.py`).

### Summary

- 50 concepts, 78 capabilities, 75 supported capabilities.
- 78 checks over 50 weaknesses, using 7 tools.
- Support states: implemented 3, supported 75.
- Languages: any 8, dockerfile 5, javascript 7, json 7, python 31, terraform 5, text 8, toml 3, typescript 7, yaml 6.
- Ecosystems: cargo 1, go 1, maven 1, npm 6, pnpm 1, pypi 6, yarn 1, and 61 not tied to one ecosystem.
- Tools: dockerfile-checks 2, flow-checks 15, gitleaks 8, internal-checks 10, osv-scanner 8, semgrep 23, trivy 12.
- Re-proved against a scan record, with a positive, a clean, a fixed and a near-miss fixture: CAP-WK-001-django-cookie-secure, CAP-WK-001-express-session, CAP-WK-001-flask-cookie-secure, CAP-WK-002-cargo-lockfile, CAP-WK-002-go-mod, CAP-WK-002-maven-pom, CAP-WK-002-npm-lockfile, CAP-WK-002-pnpm-lockfile, CAP-WK-002-poetry-lockfile, CAP-WK-002-pypi-lockfile, CAP-WK-002-yarn-lockfile, CAP-WK-003-npm-lifecycle-script, CAP-WK-003-npm-unpinned-range, CAP-WK-014-django-cookie-httponly, CAP-WK-014-express-session-httponly, CAP-WK-014-flask-cookie-httponly, CAP-WK-015-django-debug, CAP-WK-015-errorhandler-unconditional, CAP-WK-015-flask-debug, CAP-WK-016-cors-any-origin-credentials, CAP-WK-016-django-cors, CAP-WK-016-fastify-cors, CAP-WK-016-flask-cors, CAP-WK-016-koa-cors, CAP-WK-016-nestjs-cors, CAP-WK-017-npm-non-registry-dependency, CAP-WK-018-npm-insecure-lockfile-source, CAP-WK-018-pypi-insecure-lockfile-source, CAP-WK-019-npm-insecure-npmrc, CAP-WK-020-pypi-insecure-index-url, CAP-WK-021-pypi-install-hook, CAP-WK-022-pypi-unpinned-range, CAP-WK-025-aws-access-token, CAP-WK-025-generic-api-key, CAP-WK-027-dockerfile-use-specific-tags, CAP-WK-027-kubernetes-use-specific-tags, CAP-WK-028-dockerfile-remote-add, CAP-WK-029-dockerfile-download-execute, CAP-WK-030-aws-ecs-no-plaintext-secrets, CAP-WK-031-aws-ec2-no-public-ingress-acl, CAP-WK-031-aws-ec2-no-public-ingress-sgr, CAP-WK-033-kubernetes-no-mounted-hostpath, CAP-WK-033-kubernetes-no-privileged-containers, CAP-WK-034-kubernetes-no-auto-mount-service-token, CAP-WK-035-gcp-api-key, CAP-WK-036-github-fine-grained-pat, CAP-WK-036-github-pat, CAP-WK-036-gitlab-pat, CAP-WK-037-private-key, CAP-WK-038-connection-uri-password, CAP-WK-039-aws-s3-block-public-acls, CAP-WK-039-aws-s3-no-public-access-with-acl, CAP-WK-041-shell-command-built-string, CAP-WK-042-code-evaluated-from-value, CAP-WK-043-sql-statement-built-strings, CAP-WK-044-html-response-unencoded, CAP-WK-045-archive-extract-entry-paths, CAP-WK-046-upload-served-scriptable-ext, CAP-WK-047-exception-detail-to-client, CAP-WK-048-failure-path-fails-open, CAP-WK-049-request-path-built-filename, CAP-WK-050-unsafe-object-loader-untrusted, CAP-WK-051-authz-from-client-role, CAP-WK-052-request-url-outbound, CAP-WK-053-csrf-exempt-route, CAP-WK-054-session-cookie-samesite-none, CAP-WK-055-django-secret-key-literal, CAP-WK-056-allowed-hosts-wildcard, CAP-WK-057-transport-security-off, CAP-WK-058-password-hasher-md5-or-sha1, CAP-WK-059-password-validation-off, CAP-WK-060-drf-view-drops-authentication, CAP-WK-061-authentication-middleware-missing, CAP-WK-085-route-without-auth-guard, CAP-WK-086-route-without-authz-check.
- Taxonomies, read from catalog/taxonomies/: 44 CWEs named, 17 of 50 concepts in the CWE Top 25 2025, plus the OWASP Top 10:2025, the OWASP API Security Top 10:2023 and ASVS 5.0.0 at category and chapter level.

### Checks

| Check | Weakness | CWE | Languages | Frameworks | Tool | Support state | Can validate | Evidence required |
|---|---|---|---|---|---|---|---|---|
| CAP-WK-001-django-cookie-secure | WK-001 | CWE-614 | python | django | semgrep 1.187.0 | supported | yes | file_and_line_locator |
| CAP-WK-001-express-session | WK-001 | CWE-614 | javascript, typescript | express | semgrep 1.187.0 | supported | yes | file_and_line_locator |
| CAP-WK-001-flask-cookie-secure | WK-001 | CWE-614 | python | flask | semgrep 1.187.0 | supported | yes | file_and_line_locator |
| CAP-WK-002-cargo-lockfile | WK-002 | CWE-1395 | toml | cargo | osv-scanner 2.7.1 | supported | yes | lockfile_path_package_version_advisory_id |
| CAP-WK-002-go-mod | WK-002 | CWE-1395 | text | go | osv-scanner 2.7.1 | supported | yes | lockfile_path_package_version_advisory_id |
| CAP-WK-002-maven-pom | WK-002 | CWE-1395 | text | maven | osv-scanner 2.7.1 | supported | yes | lockfile_path_package_version_advisory_id |
| CAP-WK-002-npm-lockfile | WK-002 | CWE-1395 | json | npm | osv-scanner 2.7.1 | supported | yes | lockfile_path_package_version_advisory_id |
| CAP-WK-002-pnpm-lockfile | WK-002 | CWE-1395 | yaml | pnpm | osv-scanner 2.7.1 | supported | yes | lockfile_path_package_version_advisory_id |
| CAP-WK-002-poetry-lockfile | WK-002 | CWE-1395 | toml | poetry | osv-scanner 2.7.1 | supported | yes | lockfile_path_package_version_advisory_id |
| CAP-WK-002-pypi-lockfile | WK-002 | CWE-1395 | text, json, toml | pypi | osv-scanner 2.7.1 | supported | yes | lockfile_path_package_version_advisory_id |
| CAP-WK-002-yarn-lockfile | WK-002 | CWE-1395 | yaml | yarn | osv-scanner 2.7.1 | supported | yes | lockfile_path_package_version_advisory_id |
| CAP-WK-003-npm-lifecycle-script | WK-003 | CWE-829, CWE-1104 | json | npm | internal-checks 3 | supported | yes | file_and_line_locator |
| CAP-WK-003-npm-unpinned-range | WK-003 | CWE-829, CWE-1104 | json | npm | internal-checks 3 | supported | yes | file_and_line_locator |
| CAP-WK-014-django-cookie-httponly | WK-014 | CWE-1004 | python | django | semgrep 1.187.0 | supported | yes | file_and_line_locator |
| CAP-WK-014-express-session-httponly | WK-014 | CWE-1004 | javascript, typescript | express | semgrep 1.187.0 | supported | yes | file_and_line_locator |
| CAP-WK-014-flask-cookie-httponly | WK-014 | CWE-1004 | python | flask | semgrep 1.187.0 | supported | yes | file_and_line_locator |
| CAP-WK-015-django-debug | WK-015 | CWE-215 | python | django | semgrep 1.187.0 | supported | yes | file_and_line_locator |
| CAP-WK-015-errorhandler-unconditional | WK-015 | CWE-215 | javascript, typescript | express | semgrep 1.187.0 | supported | yes | file_and_line_locator |
| CAP-WK-015-flask-debug | WK-015 | CWE-215 | python | flask | semgrep 1.187.0 | supported | yes | file_and_line_locator |
| CAP-WK-016-cors-any-origin-credentials | WK-016 | CWE-942 | javascript, typescript | express | semgrep 1.187.0 | supported | yes | file_and_line_locator |
| CAP-WK-016-django-cors | WK-016 | CWE-942 | python | django | semgrep 1.187.0 | supported | yes | file_and_line_locator |
| CAP-WK-016-fastify-cors | WK-016 | CWE-942 | javascript, typescript | fastify | semgrep 1.187.0 | supported | yes | file_and_line_locator |
| CAP-WK-016-flask-cors | WK-016 | CWE-942 | python | flask | semgrep 1.187.0 | supported | yes | file_and_line_locator |
| CAP-WK-016-koa-cors | WK-016 | CWE-942 | javascript, typescript | koa | semgrep 1.187.0 | supported | yes | file_and_line_locator |
| CAP-WK-016-nestjs-cors | WK-016 | CWE-942 | javascript, typescript | nestjs | semgrep 1.187.0 | supported | yes | file_and_line_locator |
| CAP-WK-017-npm-non-registry-dependency | WK-017 | CWE-829, CWE-494 | json | npm | internal-checks 3 | supported | yes | file_and_line_locator |
| CAP-WK-018-npm-insecure-lockfile-source | WK-018 | CWE-319, CWE-494 | json | npm | internal-checks 3 | supported | yes | file_and_line_locator |
| CAP-WK-018-pypi-insecure-lockfile-source | WK-018 | CWE-319, CWE-494 | text | pypi | internal-checks 3 | supported | yes | file_and_line_locator |
| CAP-WK-019-npm-insecure-npmrc | WK-019 | CWE-295, CWE-319 | json | npm | internal-checks 3 | supported | yes | file_and_line_locator |
| CAP-WK-020-pypi-insecure-index-url | WK-020 | CWE-295, CWE-319 | text | pypi | internal-checks 3 | supported | yes | file_and_line_locator |
| CAP-WK-021-pypi-install-hook | WK-021 | CWE-829 | text | pypi | internal-checks 3 | supported | yes | file_and_line_locator |
| CAP-WK-022-pypi-unpinned-range | WK-022 | CWE-1104 | text | pypi | internal-checks 3 | supported | yes | file_and_line_locator |
| CAP-WK-023-pypi-non-registry-dependency | WK-023 | CWE-829, CWE-494 | text | pypi | internal-checks 3 | implemented | no | file_and_line_locator |
| CAP-WK-025-aws-access-token | WK-025 | CWE-798 | any | any | gitleaks 8.30.1 | supported | yes | secret_path_rule_and_line_never_the_value |
| CAP-WK-025-generic-api-key | WK-025 | CWE-798 | any | any | gitleaks 8.30.1 | supported | yes | secret_path_rule_and_line_never_the_value |
| CAP-WK-026-dockerfile-root-user | WK-026 | CWE-250 | dockerfile | docker | trivy 0.77.0 | implemented | no | file_and_line_locator |
| CAP-WK-027-dockerfile-use-specific-tags | WK-027 | CWE-1104 | dockerfile | docker | trivy 0.77.0 | supported | yes | file_and_line_locator |
| CAP-WK-027-kubernetes-use-specific-tags | WK-027 | CWE-1104 | yaml | kubernetes | trivy 0.77.0 | supported | yes | file_and_line_locator |
| CAP-WK-028-dockerfile-remote-add | WK-028 | CWE-829 | dockerfile | docker | dockerfile-checks 1 | supported | yes | file_and_line_locator |
| CAP-WK-029-dockerfile-download-execute | WK-029 | CWE-494 | dockerfile | docker | dockerfile-checks 1 | supported | yes | file_and_line_locator |
| CAP-WK-030-aws-ecs-no-plaintext-secrets | WK-030 | CWE-798 | terraform | terraform | trivy 0.77.0 | supported | yes | file_and_line_locator |
| CAP-WK-030-dockerfile-do-not-pass-secrets | WK-030 | CWE-798 | dockerfile | docker | trivy 0.77.0 | implemented | no | file_and_line_locator |
| CAP-WK-031-aws-ec2-no-public-ingress-acl | WK-031 | CWE-284 (#19) | terraform | terraform | trivy 0.77.0 | supported | yes | file_and_line_locator |
| CAP-WK-031-aws-ec2-no-public-ingress-sgr | WK-031 | CWE-284 (#19) | terraform | terraform | trivy 0.77.0 | supported | yes | file_and_line_locator |
| CAP-WK-033-kubernetes-no-mounted-hostpath | WK-033 | CWE-250 | yaml | kubernetes | trivy 0.77.0 | supported | yes | file_and_line_locator |
| CAP-WK-033-kubernetes-no-privileged-containers | WK-033 | CWE-250 | yaml | kubernetes | trivy 0.77.0 | supported | yes | file_and_line_locator |
| CAP-WK-034-kubernetes-no-auto-mount-service-token | WK-034 | CWE-522 | yaml | kubernetes | trivy 0.77.0 | supported | yes | file_and_line_locator |
| CAP-WK-035-gcp-api-key | WK-035 | CWE-798 | any | any | gitleaks 8.30.1 | supported | yes | secret_path_rule_and_line_never_the_value |
| CAP-WK-036-github-fine-grained-pat | WK-036 | CWE-798 | any | any | gitleaks 8.30.1 | supported | yes | secret_path_rule_and_line_never_the_value |
| CAP-WK-036-github-pat | WK-036 | CWE-798 | any | any | gitleaks 8.30.1 | supported | yes | secret_path_rule_and_line_never_the_value |
| CAP-WK-036-gitlab-pat | WK-036 | CWE-798 | any | any | gitleaks 8.30.1 | supported | yes | secret_path_rule_and_line_never_the_value |
| CAP-WK-037-private-key | WK-037 | CWE-321 | any | any | gitleaks 8.30.1 | supported | yes | secret_path_rule_and_line_never_the_value |
| CAP-WK-038-connection-uri-password | WK-038 | CWE-798 | any | any | gitleaks 8.30.1 | supported | yes | secret_path_rule_and_line_never_the_value |
| CAP-WK-039-aws-s3-block-public-acls | WK-039 | CWE-732 | terraform | terraform | trivy 0.77.0 | supported | yes | file_and_line_locator |
| CAP-WK-039-aws-s3-no-public-access-with-acl | WK-039 | CWE-732 | terraform | terraform | trivy 0.77.0 | supported | yes | file_and_line_locator |
| CAP-WK-041-shell-command-built-string | WK-041 | CWE-78 (#9) | python | - | flow-checks 1 | supported | yes | file_and_line_locator |
| CAP-WK-042-code-evaluated-from-value | WK-042 | CWE-95 | python | - | flow-checks 1 | supported | yes | file_and_line_locator |
| CAP-WK-043-sql-statement-built-strings | WK-043 | CWE-89 (#2) | python | - | flow-checks 1 | supported | yes | file_and_line_locator |
| CAP-WK-044-html-response-unencoded | WK-044 | CWE-79 (#1) | python | - | flow-checks 1 | supported | yes | file_and_line_locator |
| CAP-WK-045-archive-extract-entry-paths | WK-045 | CWE-22 (#6) | python | - | flow-checks 1 | supported | yes | file_and_line_locator |
| CAP-WK-046-upload-served-scriptable-ext | WK-046 | CWE-434 (#12) | python | - | flow-checks 1 | supported | yes | file_and_line_locator |
| CAP-WK-047-exception-detail-to-client | WK-047 | CWE-209 | python | - | flow-checks 1 | supported | yes | file_and_line_locator |
| CAP-WK-048-failure-path-fails-open | WK-048 | CWE-636 | python | - | flow-checks 1 | supported | yes | file_and_line_locator |
| CAP-WK-049-request-path-built-filename | WK-049 | CWE-22 (#6) | python | - | flow-checks 1 | supported | yes | file_and_line_locator |
| CAP-WK-050-unsafe-object-loader-untrusted | WK-050 | CWE-502 (#15) | python | - | flow-checks 1 | supported | yes | file_and_line_locator |
| CAP-WK-051-authz-from-client-role | WK-051 | CWE-863 (#17) | python | - | flow-checks 1 | supported | yes | file_and_line_locator |
| CAP-WK-052-request-url-outbound | WK-052 | CWE-918 (#22) | python | - | flow-checks 1 | supported | yes | file_and_line_locator |
| CAP-WK-053-csrf-exempt-route | WK-053 | CWE-352 (#3) | python | - | flow-checks 1 | supported | yes | file_and_line_locator |
| CAP-WK-054-session-cookie-samesite-none | WK-054 | CWE-352 (#3) | python | django, flask | semgrep 1.187.0 | supported | yes | file_and_line_locator |
| CAP-WK-055-django-secret-key-literal | WK-055 | CWE-321 | python | django | semgrep 1.187.0 | supported | yes | file_and_line_locator |
| CAP-WK-056-allowed-hosts-wildcard | WK-056 | CWE-20 (#18) | python | django | semgrep 1.187.0 | supported | yes | file_and_line_locator |
| CAP-WK-057-transport-security-off | WK-057 | CWE-319 | python | django | semgrep 1.187.0 | supported | yes | file_and_line_locator |
| CAP-WK-058-password-hasher-md5-or-sha1 | WK-058 | CWE-522 | python | django | semgrep 1.187.0 | supported | yes | file_and_line_locator |
| CAP-WK-059-password-validation-off | WK-059 | CWE-522 | python | django | semgrep 1.187.0 | supported | yes | file_and_line_locator |
| CAP-WK-060-drf-view-drops-authentication | WK-060 | CWE-306 (#21) | python | django, django-rest-framework | semgrep 1.187.0 | supported | yes | file_and_line_locator |
| CAP-WK-061-authentication-middleware-missing | WK-061 | CWE-306 (#21) | python | django | semgrep 1.187.0 | supported | yes | file_and_line_locator |
| CAP-WK-085-route-without-auth-guard | WK-085 | CWE-306 (#21) | python | - | flow-checks 1 | supported | yes | file_and_line_locator |
| CAP-WK-086-route-without-authz-check | WK-086 | CWE-862 (#4) | python | - | flow-checks 1 | supported | yes | file_and_line_locator |

### Limitations

One entry per check, as its record states it. A limitation is what the check cannot see, not what it might miss: it is the sentence a report carries when that check is the only one that ran.

#### CAP-WK-001-django-cookie-secure

- Django SESSION_COOKIE_SECURE is explicitly False in a conventional settings file. Environment overrides are outside this check.
- Applicability is the settings file shape alone: a project that keeps a Django-shaped settings file without listing Django still gets this check, and its finding says so.

#### CAP-WK-001-express-session

- Only the literal secure: false setting is detected, inside a session(...) options object or in an options object declared in the same file and passed to session(config). Options built in another file or by a function, and the middleware imported under another name, are not detected.

#### CAP-WK-001-flask-cookie-secure

- Flask SESSION_COOKIE_SECURE is explicitly False on an app constructed in the same file. Computed settings are outside this check.

#### CAP-WK-002-cargo-lockfile

- Only the versions Cargo.lock resolves are read, so a requirement in Cargo.toml is not this check's question.
- A path or git dependency carries no registry checksum, so it is read as the version Cargo.lock records and matched on that alone.
- The advisory match is offline against the pinned OSV crates.io snapshot, which keeps the RustSec RUSTSEC- records beside the GHSA ones, so a crate the snapshot does not carry produces no finding rather than a network lookup.

#### CAP-WK-002-go-mod

- The Go extractor reads go.mod as the package source and the versions from the go.sum beside it; go.sum on its own is not a package source the scanner accepts, so a module tree with no go.mod is not this check's finding.
- A module replaced by a filesystem path or a git revision is read at the version go.mod and go.sum record, if they record one.
- The advisory match is offline against the pinned OSV Go snapshot, so a module the snapshot does not carry produces no finding rather than a network lookup.

#### CAP-WK-002-maven-pom

- Maven resolves versions at build time and writes no lockfile, so the pom's own declarations are the set there is, and a version a parent pom or a property supplies is read only when the pom states it.
- A dependency whose version comes from dependency management or a BOM without a local override is not this check's finding.
- The advisory match is offline against the pinned OSV Maven snapshot, so a group and artifact the snapshot does not carry produces no finding rather than a network lookup.

#### CAP-WK-002-npm-lockfile

- Only the versions package-lock.json, npm-shrinkwrap.json, yarn.lock or pnpm-lock.yaml resolve are read, so a range in package.json is not this check's question.
- The advisory match is offline against the pinned OSV npm snapshot, so an advisory or a version the snapshot does not carry produces no finding rather than a network lookup.
- A dependency resolved from a git URL, a tarball or a local path carries no registry version, so no advisory is matched for it; the non-registry dependency check is the one that reports it.

#### CAP-WK-002-pnpm-lockfile

- Only the resolved versions are read, from the importers and packages blocks of the v9 layout and the packages block of the v6 layout.
- A dependency listed in the importers block with no packages entry resolves to no pin, and nothing is guessed for it.
- The advisory match is offline against the pinned OSV npm snapshot, so a package the snapshot does not carry produces no finding rather than a network lookup.

#### CAP-WK-002-poetry-lockfile

- Only the [[package]] blocks are read; a constraint in pyproject.toml is not this check's question.
- A package block that carries no version resolves to no pin, and nothing is guessed for it.
- The advisory match is offline against the pinned OSV PyPI snapshot, so a package the snapshot does not carry produces no finding rather than a network lookup.

#### CAP-WK-002-pypi-lockfile

- Uses exact versions from supported files and a pinned reviewed advisory database. No installed-environment inventory, live resolution or runtime reachability.
- A match does not establish runtime reachability, and only the 1,727 packages in the pinned PyPI snapshot are covered.

#### CAP-WK-002-yarn-lockfile

- Only the lockfile's resolved versions are read, so a dependency range in package.json is not this check's question.
- Both yarn formats are read by one reader: the v1 format and the berry format resolve to the same pins.
- The advisory match is offline against the pinned OSV npm snapshot, so a package the snapshot does not carry produces no finding rather than a network lookup.

#### CAP-WK-003-npm-lifecycle-script

- Only the three install-time script names are read: preinstall, install and postinstall. prepare, prepack, postpack and every other script name are not reported, and an empty string under one of the three still counts.
- The record points at the line of the script key, not at the command it runs, so a harmless and a destructive install hook read the same.
- Only package.json files in the uploaded tree are read, with node_modules and .git skipped, so a dependency's own install hook is not seen unless that package is vendored into the tree.

#### CAP-WK-003-npm-unpinned-range

- Only the four literal values are read: "*", "latest", "x" and an empty string. A caret, tilde or inequality range (^1.2.3, ~1.2, >=1.0.0) has a floor and is not reported, and neither is a wildcard inside a range such as 1.x.
- The four dependency sections are read (dependencies, devDependencies, optionalDependencies, peerDependencies); a range written anywhere else in the file is not.
- A workspace: or npm: alias value is skipped because its version is resolved elsewhere, and a git, URL, file or link source is the non-registry dependency check's question rather than this one's.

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

#### CAP-WK-025-aws-access-token

- Only the aws-access-token rule's findings are published. Gitleaks runs its whole default ruleset over the uploaded tree, so a secret any other rule finds is not a finding: a committed private key is counted and named in the report's limitations, the run is reported as partial, and nothing about it is reviewed.
- The scan reads the uploaded tree, not its history (gitleaks runs with --no-git), so a credential removed from the tree before upload is not seen.

#### CAP-WK-025-generic-api-key

- Only the generic-api-key rule's findings are published. Gitleaks runs its whole default ruleset over the uploaded tree, so a secret any other rule finds is not a finding: a committed private key is counted and named in the report's limitations, the run is reported as partial, and nothing about it is reviewed.
- The scan reads the uploaded tree, not its history (gitleaks runs with --no-git), so a credential removed from the tree before upload is not seen.

#### CAP-WK-026-dockerfile-root-user

- The scan reports HIGH and CRITICAL findings only, so a MEDIUM or LOW Dockerfile misconfiguration never reaches the normaliser and is not counted.
- The check applies only when the snapshot holds a file named exactly Dockerfile. A Dockerfile under another name (a Containerfile, a Dockerfile.prod) is not checked: the check reports not applicable and trivy does not run, so a root user in such a file is neither reported nor counted.

#### CAP-WK-027-dockerfile-use-specific-tags

- Only the Dockerfile's FROM lines are read. An image digest pinning is a different question and is not this check.
- A tag other than latest is not a finding here, so a mutable tag such as node:20 passes.
- The scan reports HIGH and CRITICAL findings only, so a MEDIUM or LOW misconfiguration never reaches the normaliser and is not counted.

#### CAP-WK-027-kubernetes-use-specific-tags

- The check reads container image fields in Kubernetes manifests. An image pulled by digest elsewhere, or a tag that moves under a policy outside the manifest, is not seen.
- The scan reports HIGH and CRITICAL findings only, so a MEDIUM or LOW misconfiguration never reaches the normaliser and is not counted.

#### CAP-WK-028-dockerfile-remote-add

- Only a file named exactly Dockerfile is read. A Containerfile, a Dockerfile.prod or a Dockerfile under another name is not read, so an ADD in one is neither reported nor counted.
- The clean fixture is the shared Dockerfile tree every Dockerfile check is proved clean against, not a copy of this check's own: clean is the format's claim, and a copy per check would drift from it. The check folder ships no clean tree.
- The instruction is read as one logical line: a backslash continuation is joined to the line the instruction starts on, a line whose first non-space character is # is dropped, and the keyword is matched in any case. The JSON array form, ADD ["https://example.invalid/x", "/app"], is not read.
- Flags are read in the --name=value form the builder requires for ADD, plus the bare --link. A source is remote when it carries a scheme, when it is a Git source of the form git@host:path, git:// or ssh://, or when it is a URL whose path ends in an archive suffix. A source built from a build argument or an environment variable, ADD $SOURCE /app, is not read as remote and is not reported.
- The check does not verify pinning. A remote ADD carrying --checksum is still reported, and a remote ADD whose URL names a tag or a branch is reported the same way: the finding is that the build fetches from somewhere the build does not control, not that the fetch is unverified.
- A finding says the instruction fetches from a remote source. It does not say the fetched content is malicious, that the build ran, or that the source is reachable.
- The fixtures are inert by construction, not merely unreachable: each of the three fixture Dockerfiles builds FROM a pinned tag as a non-root user, and its first failing instruction is a COPY of a path the fixture does not contain, so a build stops on a filesystem error before any instruction that could fetch or run anything; that is a property of the file and its build context, not an expectation about a shell or the network. Every host in the fixtures is in the reserved .invalid TLD (RFC 2606), which cannot resolve. The FROM, the USER line and that COPY are instructions the check reads and does not report: none of them carries an ADD source or a download.
- One finding per instruction, at the line the instruction starts on. Two remote sources in one ADD are one finding, and a remote source that also appears in a RUN is not this check's finding.
- Nothing in this package runs the tool end to end: the dockerfile-checks tool has no normalizer under dispatch/normalizers, which the run side owns, so a run that plans this check fails with no_normalizer rather than reporting coverage it does not have. What this record's evidence proves is unit level, the reader over these fixtures, and the registry validating the record.

#### CAP-WK-029-dockerfile-download-execute

- Only a file named exactly Dockerfile is read. A Containerfile or a Dockerfile under another name is not read, so a download-and-run in one is neither reported nor counted.
- The clean fixture is the shared Dockerfile tree every Dockerfile check is proved clean against, not a copy of this check's own: clean is the format's claim, and a copy per check would drift from it. The check folder ships no clean tree.
- The flow is read inside one RUN instruction: a download in one RUN and the execution of that file in a later RUN are not connected, and neither is a file downloaded during the build and run by the image's entrypoint.
- Three shapes are read: a download piped into an interpreter, a download inside a command substitution or a process substitution handed to an interpreter, and a download to a file that the same instruction then runs. A download piped into anything the reader does not name as an interpreter - tee, xargs, a build tool, a package manager - is not reported, and neither is a file written by a shell redirect rather than by the downloader's own output flag. A downloaded file and the run of it are matched by name inside the instruction, resolved the way the downloader resolves it: a bare name and ./name are the same file, and curl -O writes the basename of the URL rather than the body to stdout.
- The interpreters are the shells (sh, bash, dash, zsh, ash, ksh) and python, python2, python3, node, nodejs, perl, ruby and php. A download executed by anything else, or by a program the instruction builds first, is not reported.
- The checksum gate is read only inside the same chain and before the execution, and only when the verification names the file that is run: sha256sum, sha1sum, sha512sum, md5sum, shasum and openssl dgst with a check flag, covering the file as an argument or as a path in the text piped into them. A verification made in an earlier instruction, by a script, or against a file that is then renamed does not gate anything here, and a verification that runs after the execution gates nothing either.
- The JSON array form of RUN is not read, and neither is a heredoc. A download whose command is assembled at build time, for example through a build argument, is not recognised as a download.
- A finding says one instruction downloads and runs in the same step. It does not say the downloaded content is malicious, that the download succeeded, or that the build ran.
- The fixtures are inert by construction, not merely unreachable: each of the three fixture Dockerfiles builds FROM a pinned tag as a non-root user, and its first failing instruction is a COPY of a path the fixture does not contain, so a build stops on a filesystem error before any instruction that could fetch or run anything; that is a property of the file and its build context, not an expectation about a shell or the network. Every host in the fixtures is in the reserved .invalid TLD (RFC 2606), which cannot resolve. The FROM, the USER line and that COPY are instructions the check reads and does not report: none of them carries an ADD source or a download.
- Nothing in this package runs the tool end to end: the dockerfile-checks tool has no normalizer under dispatch/normalizers, which the run side owns, so a run that plans this check fails with no_normalizer rather than reporting coverage it does not have. What this record's evidence proves is unit level, the reader over these fixtures, and the registry validating the record.

#### CAP-WK-030-aws-ecs-no-plaintext-secrets

- The check reads a task definition's environment entries against the secret names it knows, in Terraform as written. A secret passed in some other way, or under a name it does not know, is not reported.
- The scan reports HIGH and CRITICAL findings only, so a MEDIUM or LOW misconfiguration never reaches the normaliser and is not counted.

#### CAP-WK-030-dockerfile-do-not-pass-secrets

- The check matches the variable names it knows (AWS_SECRET_ACCESS_KEY, AZURE_CLIENT_SECRET, GITHUB_TOKEN, HF_TOKEN and the rest of its list) in the final build stage. A real secret under a name that list does not hold is not reported, and this capability does not claim it.
- A secret passed through a file that the Dockerfile copies is reported by a separate condition of the same check; this fixture set does not cover it.
- The scan reports HIGH and CRITICAL findings only, so a MEDIUM or LOW misconfiguration never reaches the normaliser and is not counted.

#### CAP-WK-031-aws-ec2-no-public-ingress-acl

- The check reads network ACL rules, not security groups: a security group rule open to the world is a different check in this same capability group. A rule resolved from a variable or a module is not read.
- The scan reports HIGH and CRITICAL findings only, so a MEDIUM or LOW misconfiguration never reaches the normaliser and is not counted.

#### CAP-WK-031-aws-ec2-no-public-ingress-sgr

- The check reads security group rules for unrestricted ingress to the administrative ports it names. A rule narrowed by a variable, a module input or a rule attached at apply time is not resolved.
- The scan reports HIGH and CRITICAL findings only, so a MEDIUM or LOW misconfiguration never reaches the normaliser and is not counted.

#### CAP-WK-033-kubernetes-no-mounted-hostpath

- The check reads hostPath volumes. A volume that reaches the host through a CSI driver or a privileged sidecar is not seen here.
- The scan reports HIGH and CRITICAL findings only, so a MEDIUM or LOW misconfiguration never reaches the normaliser and is not counted.

#### CAP-WK-033-kubernetes-no-privileged-containers

- This check reads the privileged flag. hostNetwork, hostPID and hostPath are separate checks, and the hostPath one is a capability of its own in this group.
- The scan reports HIGH and CRITICAL findings only, so a MEDIUM or LOW misconfiguration never reaches the normaliser and is not counted.

#### CAP-WK-034-kubernetes-no-auto-mount-service-token

- The check reads automountServiceAccountToken from the resource's spec, which is the pod spec only for a Pod. A Deployment keeps the field under spec.template.spec, and measured on the pinned 0.77.0 binary a Deployment with the field true or false, or absent, reports nothing at all. Other workload kinds with that layout were not tested, so this capability is proved on Pods only.
- A Deployment that mounts the service account path in a container is reported by a separate condition of the same check. That finding does not prove automount coverage, and it is not this capability's evidence.
- The near_miss fixture, a Pod that mounts a projected service account token explicitly with automounting off, is unverified: the probe run that settled the Pod and Deployment cases did not cover it. It stays marked unverified until it runs against the pinned binary, and this capability does not earn a state on an unverified near_miss.
- The scan reports HIGH and CRITICAL findings only, so a MEDIUM or LOW misconfiguration never reaches the normaliser and is not counted.

#### CAP-WK-035-gcp-api-key

- Only the gcp-api-key rule's findings are published. Gitleaks runs its whole default ruleset over the uploaded tree, so a secret any other rule finds is not a finding: it is counted and named in the report's limitations, the run is reported as partial, and nothing about it is reviewed.
- The scan reads the uploaded tree, not its history (gitleaks runs with --no-git), so a credential removed from the tree before upload is not seen.
- The pinned Gitleaks 8.30.1 configuration has no Azure storage account key rule, so Azure storage account keys are not detected by this capability; its azure-ad-client-secret rule matches a different credential.
- Structurally valid means the value matches the rule's pattern, passes the rule's entropy floor, and is not a placeholder (example, changeme, dummy, xxxx, <your-key>, one repeated character, or a value from the fixture's own README). The provider is never contacted and the value is never decoded or used.
- The rule id is one of the 222 rules the pinned Gitleaks 8.30.1 default config carries, read out of the pinned binary by tools/extract_gitleaks_config.py into catalog/advisories/gitleaks-config/8.30.1.toml (binary sha256 88f91962aa2f93ac6ab281d553b9e125f5197bbbce38f9f2437f7299c32e5509, config sha256 e163e53b9e7e8a8511e77271e2b323ed057759542a6d988258afe3a1fa329caf). A rule the register does not hold cannot be named by a capability, and the count is cited from the file rather than from a summary of it.

#### CAP-WK-036-github-fine-grained-pat

- Only the github-fine-grained-pat rule's findings are published. Gitleaks runs its whole default ruleset over the uploaded tree, so a secret any other rule finds is not a finding: it is counted and named in the report's limitations, the run is reported as partial, and nothing about it is reviewed.
- The scan reads the uploaded tree, not its history (gitleaks runs with --no-git), so a credential removed from the tree before upload is not seen.
- Structurally valid means the value matches the rule's pattern, passes the rule's entropy floor, and is not a placeholder (example, changeme, dummy, xxxx, <your-key>, one repeated character, or a value from the fixture's own README). The provider is never contacted and the value is never decoded or used.
- The rule id is one of the 222 rules the pinned Gitleaks 8.30.1 default config carries, read out of the pinned binary by tools/extract_gitleaks_config.py into catalog/advisories/gitleaks-config/8.30.1.toml (binary sha256 88f91962aa2f93ac6ab281d553b9e125f5197bbbce38f9f2437f7299c32e5509, config sha256 e163e53b9e7e8a8511e77271e2b323ed057759542a6d988258afe3a1fa329caf). A rule the register does not hold cannot be named by a capability, and the count is cited from the file rather than from a summary of it.

#### CAP-WK-036-github-pat

- Only the github-pat rule's findings are published. Gitleaks runs its whole default ruleset over the uploaded tree, so a secret any other rule finds is not a finding: it is counted and named in the report's limitations, the run is reported as partial, and nothing about it is reviewed.
- The scan reads the uploaded tree, not its history (gitleaks runs with --no-git), so a credential removed from the tree before upload is not seen.
- Structurally valid means the value matches the rule's pattern, passes the rule's entropy floor, and is not a placeholder (example, changeme, dummy, xxxx, <your-key>, one repeated character, or a value from the fixture's own README). The provider is never contacted and the value is never decoded or used.
- The rule id is one of the 222 rules the pinned Gitleaks 8.30.1 default config carries, read out of the pinned binary by tools/extract_gitleaks_config.py into catalog/advisories/gitleaks-config/8.30.1.toml (binary sha256 88f91962aa2f93ac6ab281d553b9e125f5197bbbce38f9f2437f7299c32e5509, config sha256 e163e53b9e7e8a8511e77271e2b323ed057759542a6d988258afe3a1fa329caf). A rule the register does not hold cannot be named by a capability, and the count is cited from the file rather than from a summary of it.

#### CAP-WK-036-gitlab-pat

- Only the gitlab-pat rule's findings are published. Gitleaks runs its whole default ruleset over the uploaded tree, so a secret any other rule finds is not a finding: it is counted and named in the report's limitations, the run is reported as partial, and nothing about it is reviewed.
- The scan reads the uploaded tree, not its history (gitleaks runs with --no-git), so a credential removed from the tree before upload is not seen.
- Structurally valid means the value matches the rule's pattern, passes the rule's entropy floor, and is not a placeholder (example, changeme, dummy, xxxx, <your-key>, one repeated character, or a value from the fixture's own README). The provider is never contacted and the value is never decoded or used.
- The rule id is one of the 222 rules the pinned Gitleaks 8.30.1 default config carries, read out of the pinned binary by tools/extract_gitleaks_config.py into catalog/advisories/gitleaks-config/8.30.1.toml (binary sha256 88f91962aa2f93ac6ab281d553b9e125f5197bbbce38f9f2437f7299c32e5509, config sha256 e163e53b9e7e8a8511e77271e2b323ed057759542a6d988258afe3a1fa329caf). A rule the register does not hold cannot be named by a capability, and the count is cited from the file rather than from a summary of it.

#### CAP-WK-037-private-key

- Only the private-key rule's findings are published. Gitleaks runs its whole default ruleset over the uploaded tree, so a secret any other rule finds is not a finding: it is counted and named in the report's limitations, the run is reported as partial, and nothing about it is reviewed.
- The scan reads the uploaded tree, not its history (gitleaks runs with --no-git), so a credential removed from the tree before upload is not seen.
- Structurally valid means the value matches the rule's pattern, passes the rule's entropy floor, and is not a placeholder (example, changeme, dummy, xxxx, <your-key>, one repeated character, or a value from the fixture's own README). The provider is never contacted and the value is never decoded or used.
- The rule id is one of the 222 rules the pinned Gitleaks 8.30.1 default config carries, read out of the pinned binary by tools/extract_gitleaks_config.py into catalog/advisories/gitleaks-config/8.30.1.toml (binary sha256 88f91962aa2f93ac6ab281d553b9e125f5197bbbce38f9f2437f7299c32e5509, config sha256 e163e53b9e7e8a8511e77271e2b323ed057759542a6d988258afe3a1fa329caf). A rule the register does not hold cannot be named by a capability, and the count is cited from the file rather than from a summary of it.

#### CAP-WK-038-connection-uri-password

- Only this rule's findings are published. Gitleaks runs its whole ruleset over the uploaded tree, so a secret any other rule finds is not a finding here: it is counted and named in the report's limitations, the run is reported as partial, and nothing about it is reviewed.
- End-to-end integration through the runner is not demonstrated in this batch. The evidence is the digest-matched 8.30.1 binary run standalone over the fixtures, with thirteen schemes and eleven quiet shapes. The runner refuses a run whose covered checks ship different gitleaks.toml digests (config_conflict); running one run per distinct config is a change on their side, and until it lands this is standalone scanner evidence. Update (10 December 2026): the static stage now groups the covered checks by config digest and runs the tool once per group, so the config_conflict refusal this limitation described survives only in the single-invocation view, and the fixture suite exercises the grouped path end to end.
- The scan reads the uploaded tree, not its history (gitleaks runs with --no-git), so a URI removed from the tree before upload is not seen.
- The rule reads the schemes it names: postgres and postgresql, mysql and mariadb, mongodb and mongodb+srv, redis and rediss, amqp and amqps, mssql and oracle. A URI in another scheme, a JDBC connection string, a key-value pair written as separate fields (host, user, password) and a password handed to a client as an argument are not read.
- A value the rule treats as a placeholder, an interpolation or a reference is not reported: a value that begins with $, <, {, ( or %, a value that is one of the documented placeholder words (password, passwd, pwd, pass, secret, changeme, example, dummy, placeholder, redacted, todo, fixme, your-password, my-password), a run of one repeated character, and a value that names an environment lookup (os.environ, getenv, process.env, ${...}, %(...), a double underscore).
- The repository's own secret scan uses the root .gitleaks.toml, which allowlists each synthetic fixture value by an exact anchored entry, one per value. Those entries are for the fixtures and never for a shape: no path is exempted for this rule, and the allowlist does not widen. The fixture literals themselves are obviously fabricated (the S3cr3t-XX-N shape), so none of them can be mistaken for a live credential once the allowlist entry is removed.
- Gitleaks skips lock files by a built-in path allowlist, so a connection URI in package-lock.json, yarn.lock or go.sum is never reported by this check.
- A match says a URI of this shape carries a string in the password position. It does not prove the credential is live, that it grants access to anything, or that the value is not a placeholder the allowlist did not name.
- The value is never carried into a finding, a report or a log: only the path, the line and the rule are, and the tool runs with --redact as the second lock on that door.

#### CAP-WK-039-aws-s3-block-public-acls

- This check reads block_public_acls only. The other three settings of the same resource are read by checks this capability does not ship, so a bucket with one of them off is not a finding here.
- The scan reports HIGH and CRITICAL findings only, so a MEDIUM or LOW misconfiguration never reaches the normaliser and is not counted.

#### CAP-WK-039-aws-s3-no-public-access-with-acl

- The check reads the bucket ACL as written. A bucket made public by a policy, or by an account-level setting outside the Terraform, is not seen by this check.
- The scan reports HIGH and CRITICAL findings only, so a MEDIUM or LOW misconfiguration never reaches the normaliser and is not counted.

#### CAP-WK-041-shell-command-built-string

- The flow is proved inside one function body. Request data that reaches the command through a helper the handler calls, a return value, a closure, a module-level name, a class field or another file is not followed, and the check says nothing about it either way.
- Sources are the handler's own parameters, a read of a request property, and a local assigned from either in the same body. Data that arrives through a framework hook, a decorator, a thread or a queue is not seen.
- A command passed as an argument list with no shell is still a sink when request data reaches it: the check reports the flow, not the absence of shell=True, and quoting or allow-listing the value is what makes it safe.
- A handler is recognised by its route decorator (route, get, post, put, patch, delete, add_url_rule, api_route). A handler registered by a table, a router object or a framework convention outside that list is not a source, so nothing it does is reported. Two near-miss fixtures are that rule's evidence, named for it: near_miss/undecorated_parameter.py takes the value as a plain parameter, and near_miss/undecorated_request_property.py reads a request property, both build the same command and call the same sink as the positive, and the check reports nothing on either.
- A request property read through a method other than get is not a source, so request.args.getlist("x") and request.args.to_dict()["x"] are not followed; the property itself and its get call are.
- A Python file the check cannot parse is not read, so it is not counted as reviewed: it is named in a coverage limitation on the report, which says the check could not read that file.

#### CAP-WK-042-code-evaluated-from-value

- A code object built by compile() and executed later in the same function is not followed, because the value reaches the second call as a call's result.
- A value that reaches eval through a helper the handler calls, a return value, a closure, a module-level name, a class field or another file is not followed.
- A call whose bare name is eval or exec is a sink whatever object it belongs to, so a method of either name on an unrelated object is reported too.
- A Python file the check cannot parse is not read, so it is not counted as reviewed: it is named in a coverage limitation on the report, which says the check could not read that file.
- A handler is recognised by its route decorator (route, get, post, put, patch, delete, add_url_rule, api_route). A handler registered by a table, a router object or a framework convention outside that list is not a source, so nothing it does is reported. Two near-miss fixtures are that rule's evidence, named for it: near_miss/undecorated_parameter.py takes the value as a plain parameter, and near_miss/call_result.py evaluates a call's result, and the check reports nothing on either.

#### CAP-WK-043-sql-statement-built-strings

- Only the statement argument is examined. A value passed as a bound parameter is not a flow, which is the safe form.
- A statement executed through an object not named cursor, as in session.execute(...), is not reported.
- A value that reaches the statement through a helper the handler calls, a return value, a closure, a module-level name, a class field or another file is not followed.
- A Python file the check cannot parse is not read, so it is not counted as reviewed: it is named in a coverage limitation on the report, which says the check could not read that file.
- A handler is recognised by its route decorator (route, get, post, put, patch, delete, add_url_rule, api_route). A handler registered by a table, a router object or a framework convention outside that list is not a source, so nothing it does is reported. Two near-miss fixtures are that rule's evidence, named for it: near_miss/undecorated_parameter.py takes the value as a plain parameter, and near_miss/call_result_statement.py executes a statement that is a call's result, and the check reports nothing on either.

#### CAP-WK-044-html-response-unencoded

- Contextual encoding is read as an escaper from the concept's list. A value encoded by a helper the handler calls, or by the template engine because it was passed as a variable, is not seen as a flow either way.
- A value that reaches the response through a helper the handler calls, a return value, a closure, a module-level name, a class field or another file is not followed.
- A response that is not HTML is not a sink: a JSON response built with JsonResponse is not reported, because the value is data there rather than markup.
- A call whose bare name is HttpResponse or Response is a sink whatever object it belongs to.
- A Python file the check cannot parse is not read, so it is not counted as reviewed: it is named in a coverage limitation on the report, which says the check could not read that file.
- A handler is recognised by its route decorator (route, get, post, put, patch, delete, add_url_rule, api_route). A handler registered by a table, a router object or a framework convention outside that list is not a source, so nothing it does is reported. Two near-miss fixtures are that rule's evidence, named for it: near_miss/undecorated_parameter.py takes the value as a plain parameter, and near_miss/json_response.py puts it in a JSON response, where it is data, and the check reports nothing on either.

#### CAP-WK-045-archive-extract-entry-paths

- The check is recognised by the containment calls the concept names, commonpath and is_relative_to, applied to the entry's own path or a path built from it. A check written without one of those calls, such as a prefix test or a search for a parent-directory segment, is not read as a check and the extraction is still reported.
- The result has to gate the extraction: the branch that fails must leave the block before the extraction runs, or the extraction must sit inside the branch that passed. A check that only logs, or that raises after the extraction has run, does not count.
- A check in a same-file helper counts only when the helper returns the containment result, the handler branches on that result, and the helper closes over the destination the extraction writes into: the comparison is the expression, so a helper that receives the destination as a differently named parameter of its own is not read as naming it, and the extraction that helper guards is reported. The helper is read one level deep, so a helper that calls another helper, or one in another file, is not followed and the extraction it guards is reported. The comparison is textual, so a helper whose parameter carries the same name as the destination expression is read as naming the destination and the extraction stays quiet: that is a coincidence of names rather than a link the predicate understands.
- Normalising an entry path is not a check by itself: realpath, resolve, abspath and normpath are looked through and never silence the finding.
- The check has to name the directory the extraction writes into, compared as the expression: a name is read as what the handler assigned it to, so the destination written as a name in one place and as the expression it holds in another is one directory and counts. A check against a different directory is not read as a check and the extraction is reported, and so is a check against a directory the destination path is built from: a guard on BASE where the extraction writes into os.path.join(BASE, "uploads") is reported, because containment in a directory above the destination does not keep an entry inside the destination.
- The receiver has to be the archive. An extraction counts when it is called on the object a listing call was made on, or on one built from an archive class this record names - ZipFile, zipfile.ZipFile, TarFile, tarfile.TarFile and tarfile.open. The construction is followed whether it is assigned to a name, bound by a with statement, or used inline as the receiver of the extraction or of a listing. The price of that rule, stated plainly: a handler that receives an archive as a parameter and extracts it without ever listing it, def unpack(archive): archive.extractall(dest), is not reported, because the source does not say the parameter is an archive. That is a false negative on a real shape, accepted in exchange for not reporting every object's extract or extractall.
- A Python file the check cannot parse is not read, so it is not counted as reviewed: it is named in a coverage limitation on the report, which says the check could not read that file.
- A handler is recognised by its route decorator (route, get, post, put, patch, delete, add_url_rule, api_route). A handler registered by a table, a router object or a framework convention outside that list is not a source, so nothing it does is reported. Two near-miss fixtures are that rule's evidence, named for it: near_miss/undecorated_parameter.py writes the archive's entries from a plain function, and near_miss/constant_member.py extracts a member it names itself, and the check reports nothing on either.

#### CAP-WK-046-upload-served-scriptable-ext

- The check reads a destination as served when it names one of the directory names the concept lists, as an identifier or as a segment of a string literal. A served directory named some other way is not recognised, and a directory in the list that this application does not serve is read as served, so the finding says the shape is there rather than that the directory is reachable.
- The check does not know whether the server executes the extension. The list is the concept's, and an extension a particular server would not run is still reported.
- An extension check is recognised when it compares the saved name's extension against an allow-list, by a membership test or an endswith test over literal extensions, and that check has to gate the save. A check written another way, or made by a validator the framework runs before the handler, is not seen, so an upload that is checked elsewhere is still reported.
- A check that only logs, or that runs after the save, does not count.
- The save is recognised by the call names the concept lists; a write through a library this rule does not name is not seen.
- A Python file the check cannot parse is not read, so it is not counted as reviewed: it is named in a coverage limitation on the report, which says the check could not read that file.
- A handler is recognised by its route decorator (route, get, post, put, patch, delete, add_url_rule, api_route). A handler registered by a table, a router object or a framework convention outside that list is not a source, so nothing it does is reported. Two near-miss fixtures are that rule's evidence, named for it: near_miss/not_served.py saves under the request's name into a directory that is not served, and near_miss/harmless_extension.py writes a name the handler chose with an extension a server does not execute, and the check reports nothing on either.

#### CAP-WK-047-exception-detail-to-client

- The detail is read from two places: the name an except clause binds, and the calls that format a traceback or an exception - traceback.format_exc, format_exception, format_exception_only, format_tb, format_stack and sys.exc_info. A detail the handler receives another way, such as an error object returned by a call, is not followed.
- The value has to reach what the handler returns, directly or through the response calls the concept names. A detail passed through a call the rule does not name, such as a template renderer or a helper, ends the flow there and is not reported.
- A detail written to a log, or re-raised for the framework to handle, is not a leak and is not reported. That is the safe form the fixed and near-miss fixtures pin.
- The check does not read the framework's own error handling: a handler that lets the exception escape, and an application that returns debug pages because of a configuration flag, are outside what this rule reads.
- A handler is recognised by its route decorator (route, get, post, put, patch, delete, add_url_rule, api_route). A view registered another way, such as a Django view in a URL table or a DRF @api_view, is not a handler this rule reads, so a detail it returns is not reported.
- A Python file the check cannot parse is not read, so it is not counted as reviewed: it is named in a coverage limitation on the report, which says the check could not read that file.
- Two near-miss fixtures are that rule's evidence, named for it: near_miss/re_raised.py catches the failure and raises it on, leaving the response to the framework, and the fixed fixture logs the detail and returns the handler's own message, and the check reports nothing on either.

#### CAP-WK-048-failure-path-fails-open

- The check reports a pair the source shows: an authorisation call inside a try, a failure branch that does not deny, and a statement after the try that answers the request or changes state. It does not follow the exception, and it does not claim a value reaches anything - the claim is that the failure of the check permits the work.
- The failure branch is read as denying when it leaves the block (raise, return, continue, break), calls a deny (abort, redirect, send_error and the names the concept lists), or sets a name that the statement after the try gates on with a branch that leaves the block. A branch that denies some other way - a decorator, a flag read in a later function, a framework handler - is not read, and the failure is reported.
- One statement after the try is read. Where the permitted work comes later in the handler, or after an if the source does not settle, the failure is not reported. That is a false negative on a real shape, chosen so the finding is never a guess.
- A try whose body holds no authorisation call the concept names is not this shape. An authorisation decision written as a comparison rather than a call, such as a role compared inline, is not read.
- A handler is recognised by its route decorator (route, get, post, put, patch, delete, add_url_rule, api_route). A view registered another way, such as a Django view in a URL table or a DRF @api_view, is not a handler this rule reads.
- A Python file the check cannot parse is not read, so it is not counted as reviewed: it is named in a coverage limitation on the report, which says the check could not read that file.
- Two near-miss fixtures are that rule's evidence, named for it: near_miss/flag_gate.py denies through a flag the next statement refuses on, and near_miss/unrelated_try.py wraps a parse rather than an authorisation check, and the check reports nothing on either.

#### CAP-WK-049-request-path-built-filename

- A containment check is recognised in the forms the concept names: a prefix test, a relative-to test, a common-path test, and a membership test against an allow-list, and it has to gate the read. A prefix test counts only when it is applied to the normalised path, the value after realpath, resolve, abspath or normpath, because the same test on the joined but unnormalised path proves nothing: a parent-directory segment passes it. A guard written in a form this list does not name, such as a custom is_safe_path helper, is not read as a check, and an unrecognised guard form can still produce a finding.
- The result has to gate the read: the branch that fails must leave the block before the read runs, or the read must sit inside the branch that passed. A check that only logs, or that runs after the read, does not count.
- Normalising a path is not a check by itself: realpath, resolve, abspath and normpath are looked through and never silence the finding on their own.
- The check does not know whether the directory the path is joined to is the one the guard compares against, so a guard that compares against a different directory still reads as a check.
- A path built by a call this rule does not name is not followed, so a read of it is not reported.
- A Python file the check cannot parse is not read, so it is not counted as reviewed: it is named in a coverage limitation on the report, which says the check could not read that file.
- A handler is recognised by its route decorator (route, get, post, put, patch, delete, add_url_rule, api_route). A handler registered by a table, a router object or a framework convention outside that list is not a source, so nothing it does is reported. Two near-miss fixtures are that rule's evidence, named for it: near_miss/basename.py takes the directory part off the request's name before reading it, and near_miss/constant.py reads a file the handler names itself, and the check reports nothing on either.

#### CAP-WK-050-unsafe-object-loader-untrusted

- The loader calls this rule reads are named in the concept: pickle.loads, pickle.load, cPickle.loads, cPickle.load, marshal.loads, dill.loads, cloudpickle.loads, yaml.load, yaml.unsafe_load, jsonpickle.decode, torch.load, joblib.load and pandas.read_pickle. A loader this list does not name is not reported.
- The safe forms are named here so a reader can see exactly which spellings are treated as safe and which are not: a yaml.load call whose Loader argument names SafeLoader, CSafeLoader or BaseLoader, by keyword or in the position older yaml versions used, is not reported. FullLoader and UnsafeLoader are not safe and are reported, a yaml.load call that names no loader is reported, and yaml.safe_load is not one of the loader calls this rule reads at all.
- The source is the request's body: a property of the request object (data, form, files, values, json, args, query, params, body, stream, GET, POST), or a method on it that returns the body (get_data, get_json, read, readlines, readline, getvalue), carried through a decode or a decompress call the concept lists (base64, urlsafe base64, zlib/gzip decompress, unhexlify, unquote, bytes, bytearray, and the text codecs). Bytes taken through a call this rule does not list are not followed, so a loader fed by an unlisted transform is not reported.
- The check does not know whether the bytes are the caller's at the point the loader runs, or whether a middleware or a framework validator has already rejected them.
- A loader call is only read inside a route handler, recognised by its route decorator (route, get, post, put, patch, delete, add_url_rule, api_route). A loader reached from a helper, a task queue worker or a framework convention outside that list is not a source, so nothing it does is reported. Two near-miss fixtures are that rule's evidence, named for it: near_miss/safe_load.py parses the body with safe_load, and near_miss/constant.py loads a payload the handler itself carries, and the check reports nothing on either.
- A Python file the check cannot parse is not read, so it is not counted as reviewed: it is named in a coverage limitation on the report, which says the check could not read that file.

#### CAP-WK-051-authz-from-client-role

- The claim is the one the concept record states: a role, permission or privilege value from the request reaches an authorization comparison, so the decision depends on a caller-supplied value. The check establishes that a request-derived value reaches a comparison that gates a privileged action. It does not establish that this is the only authorization decision in the handler, and it does not model authorization performed by a framework decorator, a middleware or a policy layer outside the handler body.
- A privilege value bound directly to a route or framework parameter is not reported in this version, because handler parameters are not seeded as caller data. That is a known gap in this version, not evidence that the form is safe.
- The comparison is read only inside a route handler, and only when the compared value comes from the request: a property of the request object, a header or cookie read from it, or a name assigned from one of those. The server-side counterpart - a role read from the session, a token or the authenticated user - is the safe form and is not reported.
- The branch the comparison opens has to perform an action the concept lists. A comparison whose branch renders a page or reads a record is not reported, so an authorization check that only gates a read is not the finding.
- The comparison is recognised in the shapes a decision is written in: equality or inequality, a membership test, a truthiness test on the request value, and a call that takes the request value as its argument. A decision written another way is not read as a decision.
- The test has to speak of a role, a permission or a privilege, by a name or a string literal that says so. A request-supplied value compared against a constant under a name that does not say so is not reported.
- A Python file the check cannot parse is not read, so it is not counted as reviewed: it is named in a coverage limitation on the report, which says the check could not read that file.
- Two near-miss fixtures are the evidence for the narrowing, named for it: near_miss/renders.py compares a request role in a branch that only renders a page, and near_miss/not_a_role.py compares a request value that is a sort order, and the check reports nothing on either.

#### CAP-WK-052-request-url-outbound

- The check reads the URL argument and only that: the first positional argument of the outbound call. A request value passed beside the URL - a query parameter, a body, a header - is not a flow, because the request does not choose where the call goes.
- A host allow-list gates the call and the finding is not reported. The gate is the one the upload-path concept reads, applied to the host: a membership test against an allow-list, by a name that says allow-list or by a collection of literal hosts, and the branch that fails has to leave the block before the call, or the call has to sit inside the branch that passed. The check also has to be made on the host of the URL this call is handed: what each side is read from is followed through the handler's assignments and through a call's arguments, so the host taken off a URL counts as the URL, and the call is gated only when the tested host and the call's URL are read from the same place.
- A check on a different value gates nothing, and the call is reported. A handler that allow-lists one request value's host and then calls out with a different request value is reported, because the check never looked at the destination; so is a handler whose allow-list is tested against a constant while the call uses a request value. A scheme check, a path check and a length check are the same case: they test something other than the destination's host, and the suite pins the other-value case beside the scheme case.
- An allow-list check the rule cannot tie to the call is not read: a validator the framework runs before the handler, a decorator, or a check made in another function does not gate anything here, so a URL checked that way is still reported.
- The outbound calls are the ones the concept names: the requests and httpx verb functions, urllib.request.urlopen, urllib.request.Request and urlretrieve. A call issued through a session object, session.get(...), is not read, because a bare get would match any object that happens to have that method; and requests.request(method, url) is not read, because its URL is the second argument rather than the first.
- A URL built by a call this rule does not name is not followed, so a destination assembled by an unlisted helper is not reported.
- The check does not know whether the destination is internal. A URL taken from the request that passes no host check is reported whether it points inside the network or at a public service.
- A Python file the check cannot parse is not read, so it is not counted as reviewed: it is named in a coverage limitation on the report, which says the check could not read that file.
- The fixtures, one at a time: positive/app.py fetches the URL the request named and reports; positive/scheme_only.py checks the URL's scheme only and reports; clean/app.py answers from a value it holds, makes no outbound call, and reports nothing; fixed/app.py is positive/app.py with the host of that same URL checked against an allow-list before the call, and reports nothing; near_miss/table.py lets the request pick a key out of a fixed table and calls out to the URL the table holds, and reports nothing.
- positive/scheme_only.py sits beside the positive rather than in the near-miss set, and that is a conflict with this catalogue's convention worth stating: a near-miss fixture is a shape the check must stay quiet on, and a scheme check is a shape it must report, so there is no honest near-miss slot for it. It is pinned as a reporting case instead, in the slot the catalogue does support.

#### CAP-WK-053-csrf-exempt-route

- The claim is a conjunction, and both halves are read from the same file: the file has to show the CSRF protection switched on, and it has to show a state-changing route exempted from it. The scan hands this check one file at a time, so an application that declares its middleware in settings.py and its views in another module is not reported. That is a false negative on the common Django shape, not a possibility.
- The protection is read from module-level statements in four shapes: a CSRFProtect(app) call, the same call assigned to a name so the extension can be used - csrf = CSRFProtect(app), which is the form every application that exempts a route through the handle writes - an assignment to one of the settings the concept names, WTF_CSRF_ENABLED or CSRF_ENABLED, as a name or as an app config key, and a middleware list naming django.middleware.csrf.CsrfViewMiddleware. A setting assigned inside a function is not read, and a protection switched on by a framework default with nothing in the file to say so is not read either, so those applications are reported as nothing rather than as protected.
- A setting switched off outright wins over any of the four shapes: a file that assigns False to one of the protection settings is read as unprotected whatever else it contains, and a route exempted there is not reported, because there is no protection for the route to be exempted from.
- An exemption is read in two forms: a decorator on the route whose name chain names csrf and ends in exempt, and the module-level call that registers the route by name. An exemption written as a middleware exclusion list, a settings entry, a URL-table option or a call made in another module is not read. A bare exempt decorator is not read either, because any decorator could carry that name.
- The check does not verify whether an exempted route is protected another way. An exempt webhook that verifies a shared secret, and an exempt API endpoint that authenticates a bearer token, are both reported: the rule reads the exemption, not the protections around it.
- A route is state-changing when its decorator names a method in a methods list or as the decorator itself, or when the handler compares the request's method against one. A route that does neither is read as read-only and is not reported, which is a false negative on a view that accepts a write without ever testing the method.
- A route is recognised by its route decorator (route, get, post, put, patch, delete, add_url_rule, api_route), or by carrying the exemption itself, which is the only marker a Django view has. A view registered by a router object, a URL table or a DRF @api_view is not read, so an exemption on one is not reported.
- A Python file the check cannot parse is not read, so it is not counted as reviewed: it is named in a coverage limitation on the report, which says the check could not read that file.
- The fixtures, one at a time: positive/app.py switches the protection on with csrf = CSRFProtect(app) and exempts a POST route through that handle, and reports; fixed/app.py is the same module with the exemption decorator removed and nothing else changed, and reports nothing; clean/app.py never switches the protection on and exempts nothing, and reports nothing; near_miss/read_only.py exempts a route that accepts no state-changing method, and reports nothing; near_miss/disabled_globally.py exempts a state-changing route in a file that switches the protection off, and reports nothing; near_miss/split_configuration.py exempts a state-changing route in a file that never mentions the protection, which is the split-configuration false negative stated above, and reports nothing.

#### CAP-WK-054-session-cookie-samesite-none

- SESSION_COOKIE_SAMESITE is read as an explicit None in a settings-shaped Python file, and in the two Flask forms an app usually writes: app.config["SESSION_COOKIE_SAMESITE"] = None and app.config.update(SESSION_COOKIE_SAMESITE=None). A value computed at runtime, read from the environment, assembled in another module, or set through app.config.from_object or a config class is not read, and a project that sets the attribute to None in a module the scan does not see is not reported.
- Django defaults the setting to "Lax" and Flask leaves it unset, so the absent setting is not a finding and the near-miss tree is a settings module that never mentions it.
- Applicability is the settings file shape alone: a project that keeps a Django-shaped settings file without listing Django still gets this check, and its finding says so.

#### CAP-WK-055-django-secret-key-literal

- SECRET_KEY is read as a string literal, as os.environ.get or os.getenv with a string literal default, as django-environ env("SECRET_KEY", default="..."), and as a read with no default followed by `or "<literal>"`. A key assembled from parts, a key read from a settings include chain, and a key taken from a variable are not evaluated.
- An empty literal, SECRET_KEY = "", is reported: an empty constant is still a constant.
- This is not WK-025: the concept is the assignment that makes the key a constant, not a secret found anywhere in the tree, so a key file outside the settings module is neither reported nor read.
- The fixtures carry one invented placeholder string and nothing that resembles a working key; the record says so because a fixture for this concept has to hold something in the key position.
- Applicability is the settings file shape alone: a project that keeps a Django-shaped settings file without listing Django still gets this check, and its finding says so.

#### CAP-WK-056-allowed-hosts-wildcard

- ALLOWED_HOSTS is read as a list literal that holds "*", as a literal list concatenated with a literal list holding "*" in either order, as += with a literal list holding "*", and as os.environ.get or os.getenv with "*" as the default. A list built by concatenating two variables, a value read from a settings include chain, and a wildcard assembled at runtime are not evaluated.
- The documented subdomain form ".example.com" matches every subdomain of one domain and is deliberately not reported: it is not a wildcard. A bare "*" inside a string that is not a list element, such as a comment, is not read.
- Applicability is the settings file shape alone: a project that keeps a Django-shaped settings file without listing Django still gets this check, and its finding says so.

#### CAP-WK-057-transport-security-off

- The rule reads each file on its own. SECURE_HSTS_SECONDS = 0 and SECURE_SSL_REDIRECT = False are reported where they are written, and the include chain is not resolved, so a base module that sets 0 and a later module that turns the value back on is reported at the base module. The pair in positive/settings/override_back_on_base.py with positive/settings/override_back_on_production.py is a known false positive, recorded here and nowhere else: this check is implemented, so it carries no proof_scan record, and this limitation and that labelled fixture pair are the only record of it.
- A value computed at runtime, a value read from the environment, and a value assembled in a module the scan does not see are not evaluated. A commented-out assignment is not read, and neither is a value set through a dictionary update.
- Dev and test settings modules that set SECURE_HSTS_SECONDS = 0 on purpose, so that a local browser is not pinned to HSTS, are reported like any other module. The rule cannot tell a local settings module from a deployed one, and the finding says which file it read.

#### CAP-WK-058-password-hasher-md5-or-sha1

- PASSWORD_HASHERS is read as a list literal whose first entry is a quoted dotted path, in single or double quotes, whether the list holds one entry or more. A list assembled by concatenation, a list read from the environment, a tuple, and a hasher named by a variable are not evaluated.
- Only the first entry decides the finding, because that is the hasher Django uses for new passwords. A weak hasher later in the list is not reported and is the near-miss tree, and a list that holds only a weak hasher is reported, because that entry is also the first.
- Applicability is the settings file shape alone: a project that keeps a Django-shaped settings file without listing Django still gets this check, and its finding says so.

#### CAP-WK-059-password-validation-off

- AUTH_PASSWORD_VALIDATORS is read as an empty list literal. A list emptied at runtime, a list built from a constant defined elsewhere, and a project that assigns the setting to a variable are not evaluated.
- A list holding one weak validator is not reported and is the near-miss tree: the concept is that no validation runs, not that the validation is thin.
- Applicability is the settings file shape alone: a project that keeps a Django-shaped settings file without listing Django still gets this check, and its finding says so.

#### CAP-WK-060-drf-view-drops-authentication

- authentication_classes = [] is read as an empty list literal inside a class whose own base list names one of the Django REST Framework view bases the rule lists: APIView, GenericAPIView, ViewSet, GenericViewSet, ModelViewSet, ReadOnlyModelViewSet, ListAPIView, CreateAPIView, RetrieveAPIView, UpdateAPIView, DestroyAPIView, ListCreateAPIView, RetrieveUpdateAPIView, RetrieveUpdateDestroyAPIView. The base is read in the first or the last position of the base list, so a class with three or more bases that puts the view base in the middle is not read.
- A view that inherits the attribute from a project base class is not reported, because that base is not read; the clean tree holds a plain class with the same attribute to show the rule does not fire outside a view class.
- A list emptied at runtime, an empty list handed in through a mixin or a base class, and a subclass that overrides the attribute in another module are not evaluated.
- permission_classes = [AllowAny] with the default authentication in place is a different concept and is the near-miss tree; it is not reported here.

#### CAP-WK-061-authentication-middleware-missing

- MIDDLEWARE is read as a list literal and the list is searched as text, so a comment inside the list that names AuthenticationMiddleware silences a finding, and a comment that names SessionMiddleware with no real entry creates one. The two shapes are disclosed rather than matched apart: the rule cannot tell a quoted entry from a quoted word in a comment. A list built by concatenation, extended in another module, or assembled at runtime is not evaluated.
- A subclass of AuthenticationMiddleware is recognised by its name, so a project that lists accounts.middleware.CustomAuthenticationMiddleware is not reported, which is the near-miss tree. A subclass whose own name does not end in AuthenticationMiddleware is reported as missing, because the rule reads the dotted strings and cannot follow the class.
- A project that lists no session middleware at all is not reported and is the clean tree: without the session middleware the concept does not apply.
- Applicability is the settings file shape alone: a project that keeps a Django-shaped settings file without listing Django still gets this check, and its finding says so.

#### CAP-WK-085-route-without-auth-guard

- The scan hands this check one file at a time. A guard applied outside the handler's own file - a blueprint or router that carries it for every route on it, a middleware list that authenticates before the view runs, a permission class on a view set, a decorator defined in another module - is invisible, so the route is reported as unguarded. That is a false positive on those shapes, and it is the largest limitation this check has.
- A guard is read as a decorator whose chain ends in one of the names the concept lists - login_required, jwt_required, require_login, auth_required and the rest - a call in the handler's body to one of them, a read of is_authenticated or is_anonymous, or a refusal that raises 401 or 403. A guard written any other way, such as a base class whose dispatch method authenticates or a token verified in a before_request hook, is not read.
- A handler whose own name contains one of the words the concept lists as public - login, signin, signup, register, reset, verify, webhook, callback, health, public - is not reported, because a route named that way exists to serve a caller who is not signed in yet. The list is a convention the rule reads, not a proof it makes: a public-looking name on a change that should be guarded is missed, and a guarded route whose name happens to contain one of the words is not read.
- A route is state-changing when its decorator names a method in a methods list or as the decorator itself, or when the handler compares the request's method against one. A handler that accepts a write without ever naming or testing the method is read as read-only and is not reported.
- A route is recognised by its route decorator, or by one of the method decorators the concept lists. A view registered by a router object, a URL table, or a class-based view's method is not a handler this rule reads.
- A Python file the check cannot parse is not read, so it is not counted as reviewed: it is named in a coverage limitation on the report.
- The fixtures, one at a time: positive/app.py reports a POST route that moves funds with no guard; fixed/app.py is the same route with the sign-in decorator and the permission check added, and this rule reports nothing because the caller is authenticated; clean/app.py carries the sign-in decorator and a permission, and reports nothing; near_miss/public_login.py is the sign-in route itself, a write that is meant to be reachable without a session, and reports nothing; near_miss/guarded_route.py authenticates with require_login() and checks the permission with check_permission() in the body instead of a decorator, and reports nothing.

#### CAP-WK-086-route-without-authz-check

- The scan hands this check one file at a time. A guard applied outside the handler's own file - a blueprint or router that carries it for every route on it, a middleware list that authenticates before the view runs, a permission class on a view set, a decorator defined in another module - is invisible, so the route is reported as unguarded. That is a false positive on those shapes, and it is the largest limitation this check has.
- An authorization check is read as a decorator whose chain ends in one of the names the concept lists - permission_required, require_role, owner_required, permission_classes and the rest - a call in the body to one of them, a read of is_admin, is_staff, is_superuser, has_permission or is_owner, or a refusal that raises 403. A handler that scopes its work instead of testing a right, loading the record with owner_id=current_user.id so another caller's record is never found, is reported: the check reads the guard, not the query.
- The pair is disjoint. A handler that never authenticates the caller is WK-085's finding, not this one's, so one route is one finding with one reason.
- A handler whose own name contains one of the words the concept lists as public - login, signin, signup, register, reset, verify, webhook, callback, health, public - is not reported, because a route named that way exists to serve a caller who is not signed in yet. The list is a convention the rule reads, not a proof it makes: a public-looking name on a change that should be guarded is missed, and a guarded route whose name happens to contain one of the words is not read.
- A route is state-changing when its decorator names a method in a methods list or as the decorator itself, or when the handler compares the request's method against one. A handler that accepts a write without ever naming or testing the method is read as read-only and is not reported.
- A route is recognised by its route decorator, or by one of the method decorators the concept lists. A view registered by a router object, a URL table, or a class-based view's method is not a handler this rule reads.
- A Python file the check cannot parse is not read, so it is not counted as reviewed: it is named in a coverage limitation on the report.
- The fixtures, one at a time: positive/app.py reports a signed-in POST route that writes the order it was handed with no authorization check; fixed/app.py is the same route with a permission decorator added, and reports nothing; clean/app.py carries a permission and an ownership test, and reports nothing; near_miss/ownership_check.py decides ownership in the body with is_owner and a 403, and reports nothing; near_miss/read_only.py authenticates the caller and reads a list, so there is no write to authorize and it reports nothing.

<!-- /generated: coverage-matrix -->

## What a reviewed check can read inside the sandbox

A reviewed check runs in a namespace that holds the snapshot, an output directory, the pinned tool, and the files the
check's own record says it needs. Everything it reads is bound read-only; nothing in the namespace is the worker's
credentials or its network.

The files a check's own code is made of are bound from the check's record in `catalog/tools/`. The record names the module
the check starts from (`derive_ro_binds`, for the flow checks `sandbox/checks/flow_checks.py`), and the list of binds is
computed when the registry loads from what that module imports from its own folder, transitively and sorted. Two
consequences a reader should rely on:

- **Only files under `sandbox/checks` are ever bound this way.** The entry module's own folder is the whole reach of the
  derivation, so a predicate module added beside the others is bound and a path outside that folder is not.
- **A request cannot widen the list.** The binds come from the reviewed record, read again by the runner in
  `sandbox/runner/runner.py` before it mounts anything. A run request carries the targets to scan, never the mounts, so a
  caller has no field in which to ask for another file.

At the current head the flow checks bind eight files: `sandbox/checks/flow_checks.py` and the seven modules beside it
(`authz_role.py`, `entry_guard.py`, `file_read.py`, `object_loader.py`, `route_sink.py`, `upload_path.py`,
`value_flow.py`). The internal checks bind one, `sandbox/checks/internal_checks.py`. The other tools bind no code at all:
semgrep, gitleaks and trivy read the rule packs the dispatcher mounts, and osv-scanner reads the pinned advisory snapshot
at `catalog/advisories/osv-snapshot`.

The list is derived rather than written out because a hand-written one fails quietly in the worst way: a new predicate
module lands, the record still names the old files, the check dies at import, and the run reports the check as a tool
failure instead of reporting a finding. That is what happened when WK-046's predicate arrived. A test holds the runner's
derivation and the registry's to the same answer, so the two cannot drift apart.


## What a catalogue change regenerates

Four things are generated from the registry, and a change to a check's record, its rules or its fixtures makes all four
stale at once. They are regenerated in this order, and every one of them has a check that fails when it is skipped:

1. **The registry baseline**, `backend/tests/fixtures/registry-baseline.json`, with
   `python -m tests.registry_fingerprint` from `backend/`. It pins the digest of every check the catalogue holds, so a
   record edited without it leaves the next reader comparing against a fingerprint of a tree that no longer exists.
2. **Both end-to-end expectation maps**, `NO_JAVASCRIPT_EXPECTED` in `backend/tests/test_rule_packs_e2e.py` and
   `POSITIVE_FIXTURE_EXECUTED_EXEMPT` in `backend/tests/test_e2e_expectations_cover_the_catalogue.py`. Each new capability
   is named in both, with the state it actually reports on that tree and not the state of the row above it, because
   `executed`, `not_applicable` and `skipped` are different claims about the same tree.
3. **This page**, with `python scripts/generate_coverage_matrix.py`. `--check` fails when the generated section and the
   registry disagree.
4. **The public frontend projection**, `frontend/src/generated/security-catalog.ts`, with
   `node frontend/scripts/generate-security-catalog.mjs`. Its `--check` runs both as the `security-catalog` job and inside
   the web suite, so a stale projection is two red jobs rather than one.

Three of the four have been missed at least once in this phase, which is why the order is written down rather than
remembered: the baseline once, the expectation maps twice, and the frontend projection for three heads in a row, where it
went stale silently because nothing in the local suites regenerates it.


## What the fixture kinds mean

Every check folder carries the same four trees, and the state a capability may claim is earned from them rather than
declared:

- `positive/` is a tree the check must report on. **Every Python file in it has to produce exactly one finding**, so a
  concept with more than one reporting shape carries more than one file here rather than folding both shapes into one file
  and one count. `sandbox/tests/test_flow_checks.py` holds the reporting set to the file set for that reason.
- `fixed/` is the positive tree with the problem corrected, and the check must report nothing on it. When the positive tree
  holds more than one reporting shape, **every one of those shapes is corrected here**, because a fixed tree that corrects
  only the first shape proves the concept is fixable for one shape and says nothing about the others.
- `near_miss/` is a tree that looks like the problem and is not, and `clean/` is a tree with nothing to report. The check
  must stay quiet on both. A shape the check must report cannot live in either, which is why an insufficient guard, such as
  a scheme check on an outbound URL, is a second file under `positive/` and not a near miss.

A concept that reports on one file per shape also reports once per shape in a repository scan, so a concept with two
reporting shapes adds two findings to a scan of the fixture tree. The count is a consequence of the shapes, not a target.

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
    "Only .npmrc files inside the snapshot are read, not user or global npm configuration. Credentials in .npmrc are not reported here (secret findings are deferred, ADR-025)."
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
  ],
  "proof_scan": "docs/records/live-runs/2026-12-10-step-zero-promotion-scans.md"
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
  "support_state": "supported",
  "proof_scan": "docs/records/live-runs/2026-12-26-phase3-promotion-scans.md",
  "evidence_requirements": [
    "secret_path_rule_and_line_never_the_value"
  ],
  "fixtures": {
    "positive": "fixtures/positive",
    "clean": "fixtures/clean",
    "fixed": "fixtures/fixed",
    "near_miss": "fixtures/near_miss"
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
    "unmapped": "fixtures/unmapped",
    "fixed": "fixtures/fixed",
    "near_miss": "fixtures/near_miss"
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

Test with a source fixture and npm lockfile that activate both specialists, valid structured reviewer output, then verify persisted activity, evidence links, one report and truthful coverage. Also inject malformed responses, rate limits, recoverable tool failure and cancellation; preserve valid results where safe and report exclusions. These are functional scenarios to run, not claimed results. See [gaps.md](gaps.md).

## Deploying it: three notes the matrices above do not cover

The authorization matrix and the coverage matrix are generated from the routes and the check registry, so they say what a
route allows and what a check proves. Three findings from
the stage-1 re-read of the auth and identity path belong here.

- **The caller's address.** uvicorn rewrites `request.client` from `X-Forwarded-For` when its socket peer is loopback,
  before `client_key` reads it. In the compose stack the peer is the web container on the `edge` network that
  `TRACEX_TRUSTED_PROXIES` names, so uvicorn leaves the peer alone and the API's own list decides what the header is
  worth; the per-caller rate limits key on the caller's address.
- **Registration enumerates.** `/auth/register` answers `409 email_taken` for an address that exists, while login and
  password reset do not. Accepted as a signup tradeoff, and ADR-049 already records it as an existing channel.
- **Password reset is a timing oracle.** The body is the same for a known and an unknown address; the work is not, since
  only the known path writes a token and an audit row. Accepted and recorded with that reason.

None of the three is a code change, and none weakens a row above: the first is how the stack's network is laid out, and the
other two are answers the product chose to give.
