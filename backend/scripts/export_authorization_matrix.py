"""Write (or --check) the authorization matrix generated from the declared policy. No database connection is made."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import create_engine

from tracex.api.app import create_app
from tracex.core.limits import load_limits, repo_root
from tracex.core.settings import Settings
from tracex.security.authz_matrix import (
    ACCOUNT,
    ACCOUNT_SCOPE,
    NO_SCOPE,
    POLICY,
    PRE_SESSION,
    PROJECT_SCOPE,
    PUBLIC,
    RoutePolicy,
    drift,
)

#: The matrix is one section of docs/security.md, between the two markers below. It used to be a file of its own in
#: a file of its own; the page it now belongs to holds the authorization matrix, the coverage matrix and the hybrid
#: integration page together, and the generated part stays generated: this script is the only writer of what is
#: between the markers.
DOC = repo_root() / "docs" / "security.md"
BEGIN = "<!-- generated: authorization-matrix -->"
END = "<!-- /generated: authorization-matrix -->"

PREAMBLE = """## Authorization matrix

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
"""

RATE_LIMITING = """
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
"""

NOT_COVERED = """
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
- **Routes that do not exist yet.** Every Phase 4 route: Ask TraceX, patch preview and draft pull requests. When one is
  added, the drift check in this file's test fails until it has a row.
"""


def _row(p: RoutePolicy) -> str:
    caller = {ACCOUNT: "Signed-in account", PRE_SESSION: "Anyone, no session yet", PUBLIC: "Anyone"}[p.access]
    ownership = {
        NO_SCOPE: "-",
        ACCOUNT_SCOPE: "Connection belongs to the caller and is not revoked",
        PROJECT_SCOPE: "Project belongs to the caller and is active",
    }[p.scope]
    if p.ownership:
        ownership = p.ownership
    if not p.mutating:
        csrf = "-"
    elif p.csrf_required:
        csrf = "Required"
    else:
        csrf = "Origin only"
    unauth = "401" if p.access == ACCOUNT else "-"
    cross = "-" if p.scope == NO_SCOPE else "404"
    return f"| {p.method} | `{p.path}` | {caller} | {ownership} | {csrf} | {unauth} | {cross} | {p.purpose} |"


def build_app() -> FastAPI:
    with tempfile.TemporaryDirectory() as d:
        settings = Settings(session_secret=SecretStr("x" * 40), secret_store_dir=Path(d) / "s", object_store_dir=Path(d) / "o")
        return create_app(create_engine("postgresql+psycopg://u:p@localhost/none"), settings, load_limits())


def render() -> str:
    rows = "\n".join(_row(p) for p in sorted(POLICY, key=lambda r: (r.path, r.method)))
    return PREAMBLE + rows + "\n" + RATE_LIMITING + NOT_COVERED


def splice(document: str, section: str) -> str:
    """The page with the generated section replaced, and nothing else touched."""
    before, marker, rest = document.partition(BEGIN)
    if not marker:
        raise SystemExit(f"{DOC} has no {BEGIN} marker")
    _, end_marker, after = rest.partition(END)
    if not end_marker:
        raise SystemExit(f"{DOC} has no {END} marker")
    return f"{before}{BEGIN}\n{section.rstrip()}\n\n{END}{after}"


def main() -> int:
    problems = drift(build_app())
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    section = render()
    if "--check" in sys.argv:
        current = DOC.read_text() if DOC.exists() else ""
        if splice(current, section) != current:
            print("Authorization matrix is out of date. Run: python backend/scripts/export_authorization_matrix.py", file=sys.stderr)
            return 1
        return 0
    DOC.write_text(splice(DOC.read_text(), section))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
