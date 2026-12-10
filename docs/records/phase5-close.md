# Phase 5 close, 10 December 2026

Phase 5 closes at 50 concepts. Scope 5.1 took the catalogue to 40 and merged; scope 5.2 adds the last ten, writes the
derived artefacts once on the final tree, and closes the phase. Scope 5.3, which would have taken the catalogue to 100,
does not happen: the owner closed the phase at 50 on 10 December.

This record names what landed, the check that proved each piece, the numbers read from the registry on `main`, and what
the phase deliberately does not claim.

## What landed

The eight configuration and authentication concepts came from Zeinab Ahmed in one commit, `7880579b`, authored and
committed under her name, on top of `8555a0c3`. They were verified before they were applied: the bundle hash matched her
note, the commit had a single parent, author and committer were both hers, 81 files changed, and nothing touched the
baseline registry, `.gitleaks.toml` or the two end-to-end expectation maps. Her per-rule numbers were re-measured with
the pinned Semgrep 1.187.0, one invocation per rule: positives 4, 4, 5, 3, 4, 1, 3, 1 for `WK-054` to `WK-061`, clean,
fixed and near-miss trees 0, errors 0, and 0 findings outside each rule's own folder across all 76 check folders that
existed at that commit.

| Concept | What it reports | The check that proved it |
|---|---|---|
| `WK-054` session cookie without SameSite | `SESSION_COOKIE_SAMESITE = None`, in the setting and in the Flask config | `catalog/checks/CAP-WK-054-session-cookie-samesite-none`, four positive trees, three quiet ones |
| `WK-055` signing key written as a literal | `SECRET_KEY` assigned a constant, including as an environment default | `catalog/checks/CAP-WK-055-django-secret-key-literal` |
| `WK-056` host allow-list that accepts any host | `ALLOWED_HOSTS` containing `*`, including in a concatenation | `catalog/checks/CAP-WK-056-allowed-hosts-wildcard` |
| `WK-057` transport security turned off in a settings module | `SECURE_HSTS_SECONDS = 0` and `SECURE_SSL_REDIRECT = False` where they are written | `catalog/checks/CAP-WK-057-transport-security-off` |
| `WK-058` password hasher that is MD5 or SHA1 | the first entry of `PASSWORD_HASHERS` | `catalog/checks/CAP-WK-058-password-hasher-md5-or-sha1` |
| `WK-059` password validation turned off | an empty `AUTH_PASSWORD_VALIDATORS` | `catalog/checks/CAP-WK-059-password-validation-off` |
| `WK-060` DRF view that drops authentication | `authentication_classes = []` on a class naming a listed view base | `catalog/checks/CAP-WK-060-drf-view-drops-authentication` |
| `WK-061` authentication middleware missing | a `MIDDLEWARE` list with session middleware and no authentication middleware | `catalog/checks/CAP-WK-061-authentication-middleware-missing` |
| `WK-085` state-changing route with no authentication | a POST, PUT, PATCH or DELETE route whose handler proves nothing about the caller | `catalog/checks/CAP-WK-085-route-without-auth-guard` |
| `WK-086` state-changing route with no authorization check | a route that authenticates the caller and never asks whether this caller may make the change | `catalog/checks/CAP-WK-086-route-without-authz-check` |

The pair sits on the flow-check seam, not on Semgrep: `sandbox/checks/route_guard.py` reads the decorators, the calls and
the attribute reads in the handler, and `sandbox/tests/test_route_guard.py` proves each predicate. Both are `implemented`,
not `supported`, because neither carries the scan record a promotion needs.

## The steps that did not land

| Step | State | What is left |
|---|---|---|
| 5.3, the catalogue to 100 | dropped by the owner on 10 December | Nothing. The 50 concepts are the phase, and the blueprint asks for no count |
| 2.2, the JavaScript and TypeScript index | dropped with 5.3 | The JavaScript rules stay as Semgrep packs; the index is not built |
| 2.4, the remaining injection and output concepts | dropped with 5.3 | Those weaknesses stay uncovered and the coverage matrix says so by omission |
| The eleven-concept extension that reached 70 | dropped | It existed only to reach the old number |
| Batch 5 (`WK-082`, `WK-083`, `WK-084`) | written and never landed | `WK-082` and `WK-084` mapped to CWEs the closed taxonomy already assigns to `WK-071`, `WK-076` and the pair, so they were dropped rather than forced |

## The numbers on `main`

Read from the registry on a clean checkout of `c6a0269c`, not restated from the plan:

- 50 concepts, 78 checks, 75 rules, 0 loader errors.
- 20 checks can produce a validated finding (`supported`); the other 58 are `implemented`. The ten concepts this scope
  added are all `implemented`: their fixtures prove the rule fires and stays quiet, which is what `implemented` means.
- Checks by engine: 23 Semgrep, 15 flow checks, 12 Trivy, 10 internal checks, 8 OSV-Scanner, 8 Gitleaks, 2 Dockerfile.
- 162 files changed across the scope, 24750 insertions and 334 deletions, in 20 commits. Zeinab's commit is one of
  them, untouched.

## The proofs

The whole pipeline matrix ran on the merged head `7edb874d` and every job passed: `changes`, `change-size`,
`secret-scan`, `docs-paths`, `traceability`, `contract`, `security-catalog`, `coverage-matrix`, `corpus-owasp-python`,
`corpus-near-miss`, `skip-report`, `backend-static`, `backend`, `backend-tests` (four shards), `isolation`, `tool-e2e`
(three shards), `tool-e2e-cover`, `migration-rollback`, `docker`, `web`, `web-e2e`, `web-e2e-real` and `ci-required`.
The run is `48642857873` on the repository's Actions page.

The generated artefacts were written once on that tree, not once per concept: `backend/tests/fixtures/registry-baseline.json`,
`docs/security.md`, `frontend/src/generated/security-catalog.ts`, `docs/records/corpus/near-miss-baseline.json`, and the
two expectation maps `backend/tests/test_e2e_expectations_cover_the_catalogue.py` and `backend/tests/test_rule_packs_e2e.py`.
The map entries were measured on the tree before they were written, so each one names the state the check really carries
there.

The near-miss corpus records ten new entries and no cross-fire from the pair.

Three reds were fixed at their cause in the last stretch, and none by widening an assertion:

1. The pair read any handler carrying a route decorator, so a fixture's own `@route` helper counted as a route and the
   pair reported a route in five sibling positive trees. A route is now read only when the decorator that registers it
   reaches through an object, which is how Flask, FastAPI and Django all register one.
2. `backend/tests/test_rule_packs_e2e.py` asserted that every Python file in a positive tree reports. That is false for a
   settings include chain, where the safe half of the chain sits in the same tree. The files that are expected to stay
   quiet are now named per capability with the reason, and an entry naming a file the tree does not have fails.
3. `backend/tests/test_scanner_expansion.py` read only the top level of a framework fixture tree, so a settings package
   crashed it. It now collects every file under the tree.

## What the new checks do not claim

- Both route-guard checks read one file at a time. A guard applied by a blueprint, a router, a middleware list or a
  decorator in another module is invisible, so the route is reported as unguarded. Each record says so, and it is the
  largest limitation either has.
- `WK-057` reports a value where it is written and does not resolve the include chain, so a base module that sets `0`
  and a later module that turns the value back on is reported at the base module. That pair is labelled a known false
  positive in the check's limitation, and it is the only record of it: the check is `implemented`, so it carries no scan
  record.
- `WK-060` reads the fourteen Django REST Framework view bases in the first or the last position of a class's base list,
  so a view base in the middle of three is not read.
- `WK-061` searches the `MIDDLEWARE` list as text, so a comment inside the list that names the middleware silences a
  finding and a comment that names the session middleware creates one. A structural version was built and rejected: it
  fired on its own near-miss tree.

## Closing checks

| Check | Result | Evidence |
|---|---|---|
| The registry loads with no errors and the phase number is the registry's, not a promise | pass | 50 concepts, 78 checks, 75 rules, 0 errors on `c6a0269c` |
| Every capability added here has four fixture trees and a rule that fires on the positive and stays quiet on the other three | pass | the four `catalog/checks/CAP-WK-05*/` and `catalog/checks/CAP-WK-06*/` trees, the pair included; `backend/tests/test_rule_packs_e2e.py` and `sandbox/tests/test_flow_checks.py` |
| No check reports on another capability's positive fixture | pass | `sandbox/tests/test_flow_checks.py::test_each_flow_capability_reports_exactly_the_flows_it_claims`, which is what caught the pair reading a fixture's own route helper |
| Every capability is named by an end-to-end expectation or exempt with a reason | pass | `backend/tests/test_e2e_expectations_cover_the_catalogue.py`, three tests |
| The derived artefacts match the catalogue | pass | `python -m tests.registry_fingerprint`, `python scripts/generate_coverage_matrix.py --check`, `node frontend/scripts/generate-security-catalog.mjs` and `python backend/scripts/corpus_near_miss.py --check`, all in the matrix |
| The Go capability is scanned rather than refused | pass | `backend/tests/test_dependency_scan.py`; the lockfile gate takes the scanner's own accepted list, so `go.mod` reaches the tool |
| Docs and traceability are consistent | pass | `python scripts/check_docs_paths.py` (136 documents) and `python scripts/check_traceability.py` (35 rows, 35 requirements, 0 problems) |

Phase 5 is closed at 50 concepts, with 20 checks able to produce a validated finding and every one of the other 58
carrying a limitation that says what it does not read.
