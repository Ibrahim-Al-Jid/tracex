"""The declared authorization policy for every route, and the check that the declaration matches the app.

Enforcement lives where requests are handled: ``tracex.api.app.principal_dep`` resolves the session and applies
the CSRF and Origin checks, ``tracex.security.authorization`` scopes every object to the calling account. This
module is the written record of what that enforcement has to produce, route by route, and the single source the
generated section of ``docs/security.md``) and ``tests/test_authorization_matrix.py`` read.
A route registered without a row here fails the drift check, and so does a row without a route.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from fastapi import FastAPI

Access = Literal["public", "pre-session", "account"]
Scope = Literal["none", "account", "project"]

PUBLIC: Access = "public"
PRE_SESSION: Access = "pre-session"
ACCOUNT: Access = "account"

NO_SCOPE: Scope = "none"
ACCOUNT_SCOPE: Scope = "account"
PROJECT_SCOPE: Scope = "project"

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

# The only routes answered without a session. Everything else under /v1 needs one, and everything under /auth
# runs before one exists.
PUBLIC_PATHS = frozenset({"/v1/health", "/v1/health/live", "/v1/health/ready", "/v1/openapi.json"})


@dataclass(frozen=True)
class RoutePolicy:
    method: str
    path: str
    access: Access
    scope: Scope
    purpose: str
    #: Overrides the generated "Ownership check" wording when a route proves something other than the default for
    #: its scope. The restore route needs a project that is deleted, where every other project route needs an active one.
    ownership: str | None = None

    @property
    def mutating(self) -> bool:
        return self.method not in SAFE_METHODS

    @property
    def origin_required(self) -> bool:
        """Every mutation needs an allowed Origin, with or without a session."""
        return self.mutating

    @property
    def csrf_required(self) -> bool:
        """A signed-in mutation also needs the CSRF token bound to the session; there is none before a session."""
        return self.access == ACCOUNT and self.mutating


POLICY: tuple[RoutePolicy, ...] = (
    # Public
    RoutePolicy("GET", "/v1/health", PUBLIC, NO_SCOPE, "Liveness probe (kept for existing probes)"),
    RoutePolicy("GET", "/v1/health/live", PUBLIC, NO_SCOPE, "Liveness probe: the process answers"),
    RoutePolicy("GET", "/v1/health/ready", PUBLIC, NO_SCOPE, "Readiness probe: the database answers"),
    RoutePolicy("GET", "/v1/openapi.json", PUBLIC, NO_SCOPE, "OpenAPI contract document"),
    # Before a session exists (ADR-015): Origin checked, no CSRF token yet, rate limited per client address
    RoutePolicy("POST", "/auth/register", PRE_SESSION, NO_SCOPE, "Create an account"),
    RoutePolicy("POST", "/auth/login", PRE_SESSION, NO_SCOPE, "Sign in and issue a session"),
    RoutePolicy("POST", "/auth/password-reset/request", PRE_SESSION, NO_SCOPE, "Start a password reset"),
    RoutePolicy("POST", "/auth/password-reset/confirm", PRE_SESSION, NO_SCOPE, "Set a new password from a reset token"),
    # Session and account
    RoutePolicy("GET", "/v1/session", ACCOUNT, NO_SCOPE, "Caller's account id and CSRF token"),
    RoutePolicy("GET", "/v1/account", ACCOUNT, NO_SCOPE, "The caller's own name, email and avatar"),
    RoutePolicy("PATCH", "/v1/account", ACCOUNT, NO_SCOPE, "Edit the caller's display name and username"),
    RoutePolicy("PUT", "/v1/account/default-model", ACCOUNT, NO_SCOPE, "Choose the caller's default review model"),
    RoutePolicy("GET", "/v1/account/code-sharing", ACCOUNT, NO_SCOPE, "Whether scans may send source code to a model"),
    RoutePolicy("PUT", "/v1/account/code-sharing", ACCOUNT, NO_SCOPE, "Choose whether scans may send source code to a model"),
    RoutePolicy("POST", "/v1/logout", ACCOUNT, NO_SCOPE, "Revoke the presented session"),
    RoutePolicy("POST", "/v1/projects", ACCOUNT, NO_SCOPE, "Create a project"),
    RoutePolicy("GET", "/v1/projects", ACCOUNT, NO_SCOPE, "List the caller's projects"),
    RoutePolicy("GET", "/v1/model-connections", ACCOUNT, NO_SCOPE, "List the caller's model connections"),
    RoutePolicy("POST", "/v1/model-connections", ACCOUNT, NO_SCOPE, "Store a provider key"),
    RoutePolicy("GET", "/v1/model-connections/providers", ACCOUNT, NO_SCOPE,
                "Provider ids a connection may name, from the model catalogue"),
    RoutePolicy("POST", "/v1/model-connections/{connection_id}/verify", ACCOUNT, ACCOUNT_SCOPE, "Verify a connection with the provider"),
    RoutePolicy("POST", "/v1/model-connections/{connection_id}/rotate", ACCOUNT, ACCOUNT_SCOPE, "Replace a connection's stored key"),
    RoutePolicy("GET", "/v1/model-connections/{connection_id}/models", ACCOUNT, ACCOUNT_SCOPE, "Models a connection offers"),
    RoutePolicy("GET", "/v1/model-connections/{connection_id}/history", ACCOUNT, ACCOUNT_SCOPE,
                "Safe verification history of a connection"),
    RoutePolicy("DELETE", "/v1/model-connections/{connection_id}", ACCOUNT, ACCOUNT_SCOPE, "Revoke a connection"),
    RoutePolicy("GET", "/v1/github/install/start", ACCOUNT, NO_SCOPE,
                "Send the browser to GitHub to install the App, with a state bound to this session"),
    RoutePolicy("GET", "/v1/github/install/callback", ACCOUNT, NO_SCOPE,
                "Take the browser back from GitHub, check the state, and register the installation"),
    RoutePolicy("POST", "/v1/github/installations", ACCOUNT, NO_SCOPE,
                "Register an installation by numeric id (trusted client; 503 when App OAuth is configured)"),
    RoutePolicy("GET", "/v1/github/installations", ACCOUNT, NO_SCOPE, "List the caller's GitHub installations"),
    RoutePolicy("GET", "/v1/github/installations/{github_connection_id}/repositories", ACCOUNT, ACCOUNT_SCOPE,
                "Repositories an installation grants"),
    RoutePolicy("GET", "/v1/github/available-installations", ACCOUNT, NO_SCOPE,
                "Installations the App can see on GitHub, marked with what is already connected and by whom"),
    RoutePolicy("GET", "/v1/github/installations/{github_connection_id}/repositories/{owner}/{name}/refs", ACCOUNT,
                ACCOUNT_SCOPE, "Branches and tags of one repository the installation grants"),
    RoutePolicy("GET", "/v1/github/installations/{github_connection_id}/repositories/{owner}/{name}/resolve", ACCOUNT,
                ACCOUNT_SCOPE, "The commit a branch, tag or commit id names now, resolved before an import"),
    RoutePolicy("POST", "/v1/projects/{project_id}/github-intakes", ACCOUNT, PROJECT_SCOPE,
                "Read a granted GitHub repository at a pinned commit into the project"),
    # Projects
    RoutePolicy("GET", "/v1/projects/{project_id}", ACCOUNT, PROJECT_SCOPE, "Read one project"),
    RoutePolicy("PATCH", "/v1/projects/{project_id}", ACCOUNT, PROJECT_SCOPE, "Rename a project"),
    RoutePolicy("DELETE", "/v1/projects/{project_id}", ACCOUNT, PROJECT_SCOPE, "Mark a project for deletion"),
    RoutePolicy("POST", "/v1/projects/{project_id}/restore", ACCOUNT, PROJECT_SCOPE, "Restore a deleted project inside its window",
                ownership="Project belongs to the caller and is deleted, inside its restore window (410 after it, 404 once purged)"),
    RoutePolicy("PUT", "/v1/projects/{project_id}/findings/{finding_id}/override", ACCOUNT, PROJECT_SCOPE,
                "Set or remove the owner override of one finding's priority",
                ownership="Project belongs to the caller and the finding belongs to that project (404 otherwise)"),
    RoutePolicy("PUT", "/v1/projects/{project_id}/findings/{finding_id}/disposition", ACCOUNT, PROJECT_SCOPE,
                "Record the owner's decision about one finding: false positive, accepted risk, fixed, or open again",
                ownership="Project belongs to the caller and the finding belongs to that project (404 otherwise)"),
    # Assets, uploads and artifacts
    RoutePolicy("POST", "/v1/projects/{project_id}/assets", ACCOUNT, PROJECT_SCOPE, "Register a source asset"),
    RoutePolicy("PATCH", "/v1/projects/{project_id}/assets/{asset_id}", ACCOUNT, PROJECT_SCOPE,
                "Declare an asset's exposure and business criticality"),
    RoutePolicy("POST", "/v1/projects/{project_id}/assets/{asset_id}/contracts", ACCOUNT, PROJECT_SCOPE,
                "Store an OpenAPI document as an artifact version of kind openapi",
                ownership="Project belongs to the caller and the asset belongs to that project (404 otherwise)"),
    RoutePolicy("POST", "/v1/projects/{project_id}/artifact-links", ACCOUNT, PROJECT_SCOPE,
                "Record that one artifact version refers to another, verified against both stored digests",
                ownership="Project belongs to the caller and both artifact versions belong to that project (404 for the "
                          "project, 422 for a side that is absent, superseded or the same version twice)"),
    RoutePolicy("POST", "/v1/projects/{project_id}/assets/{asset_id}/policies", ACCOUNT, PROJECT_SCOPE,
                "Store an internal policy as an artifact version of kind policy",
                ownership="Project belongs to the caller and the asset belongs to that project (404 otherwise)"),
    RoutePolicy("POST", "/v1/projects/{project_id}/assets/{asset_id}/observations", ACCOUNT, PROJECT_SCOPE,
                "Import an observation as rows on the natural key: one row per record, all or none",
                ownership="Project belongs to the caller and the asset belongs to that project (404 otherwise)"),
    RoutePolicy("GET", "/v1/projects/{project_id}/assets/{asset_id}/observations", ACCOUNT, PROJECT_SCOPE,
                "List the observations imported against one asset, one page at a time",
                ownership="Project belongs to the caller and the asset belongs to that project (404 otherwise)"),
    RoutePolicy("GET", "/v1/projects/{project_id}/assets/{asset_id}/policies", ACCOUNT, PROJECT_SCOPE,
                "List the policy versions stored against one asset, one page at a time",
                ownership="Project belongs to the caller and the asset belongs to that project (404 otherwise)"),
    RoutePolicy("GET", "/v1/projects/{project_id}/assets", ACCOUNT, PROJECT_SCOPE, "List assets"),
    RoutePolicy("GET", "/v1/projects/{project_id}/artifact-links", ACCOUNT, PROJECT_SCOPE,
                "List the links recorded in the project, one page at a time",
                ownership="Project belongs to the caller (404 otherwise, the same answer a missing id gets)"),
    RoutePolicy("GET", "/v1/projects/{project_id}/artifacts", ACCOUNT, PROJECT_SCOPE, "List artifact versions"),
    RoutePolicy("GET", "/v1/projects/{project_id}/artifacts/{artifact_version_id}/inventory", ACCOUNT,
                PROJECT_SCOPE, "Read the file inventory a scan stored for one artifact version",
                ownership="Project belongs to the caller and the artifact version belongs to that project (404 otherwise)"),
    RoutePolicy("POST", "/v1/projects/{project_id}/upload-intents", ACCOUNT, PROJECT_SCOPE, "Open an upload intent"),
    RoutePolicy("PUT", "/v1/projects/{project_id}/upload-intents/{intent_id}/content", ACCOUNT, PROJECT_SCOPE, "Write upload bytes"),
    RoutePolicy("POST", "/v1/projects/{project_id}/artifacts/finalize", ACCOUNT, PROJECT_SCOPE, "Validate and record the artifact"),
    # Scans
    RoutePolicy("POST", "/v1/projects/{project_id}/scans", ACCOUNT, PROJECT_SCOPE, "Queue a scan"),
    RoutePolicy("GET", "/v1/projects/{project_id}/scans", ACCOUNT, PROJECT_SCOPE, "List scans"),
    RoutePolicy("GET", "/v1/projects/{project_id}/scans/{scan_id}/status", ACCOUNT, PROJECT_SCOPE, "Scan state and stages"),
    RoutePolicy("POST", "/v1/projects/{project_id}/scans/{scan_id}/cancel", ACCOUNT, PROJECT_SCOPE, "Cancel a scan"),
    RoutePolicy("GET", "/v1/projects/{project_id}/scans/{scan_id}/report", ACCOUNT, PROJECT_SCOPE, "Stored report"),
    RoutePolicy("GET", "/v1/projects/{project_id}/scans/{scan_id}/tools", ACCOUNT, PROJECT_SCOPE,
                "The tools a review ran"),
    RoutePolicy("GET", "/v1/projects/{project_id}/scans/{scan_id}/tools/{tool_run_id}/output", ACCOUNT, PROJECT_SCOPE,
                "What one tool reported, while its retention window lasts"),
    RoutePolicy("GET", "/v1/projects/{project_id}/scans/{scan_id}/report.pdf", ACCOUNT, PROJECT_SCOPE,
                "Stored report as a PDF"),
    RoutePolicy("GET", "/v1/projects/{project_id}/scans/{scan_id}/export", ACCOUNT, PROJECT_SCOPE, "JSON export of the stored report"),
    RoutePolicy("GET", "/v1/projects/{project_id}/scans/{scan_id}/report.sarif", ACCOUNT, PROJECT_SCOPE,
                "SARIF export of the stored report"),
    RoutePolicy("GET", "/v1/projects/{project_id}/scans/{scan_id}/evidence", ACCOUNT, PROJECT_SCOPE, "Evidence for a run (cursor page)"),
    RoutePolicy("GET", "/v1/projects/{project_id}/scans/{scan_id}/evidence/{evidence_id}", ACCOUNT, PROJECT_SCOPE,
                "Evidence locator and digest"),
    RoutePolicy("GET", "/v1/projects/{project_id}/scans/{scan_id}/findings", ACCOUNT, PROJECT_SCOPE, "Findings for a run"),
    RoutePolicy("GET", "/v1/projects/{project_id}/scans/{scan_id}/findings/{finding_id}", ACCOUNT, PROJECT_SCOPE, "One finding"),
)


def declared() -> dict[tuple[str, str], RoutePolicy]:
    return {(p.method, p.path): p for p in POLICY}


def registered(app: FastAPI) -> set[tuple[str, str]]:
    """Every method and path the app answers. HEAD is answered from GET, so it is not a row of its own."""
    out: set[tuple[str, str]] = set()
    for route in app.routes:
        path = getattr(route, "path", None)
        if not path:
            continue
        for method in getattr(route, "methods", None) or ():
            if method != "HEAD":
                out.add((method, path))
    return out


def _shape_problems(p: RoutePolicy) -> list[str]:
    """Invariants that stop a new route from being declared with a weaker shape than its path implies."""
    out: list[str] = []
    where = f"{p.method} {p.path}"
    if "{project_id}" in p.path and p.scope != PROJECT_SCOPE:
        out.append(f"{where}: carries a project id but is not scoped to a project")
    if p.scope == PROJECT_SCOPE and "{project_id}" not in p.path:
        out.append(f"{where}: claims project scope without a project id in the path")
    has_connection = "{connection_id}" in p.path or "{github_connection_id}" in p.path
    if has_connection and p.scope != ACCOUNT_SCOPE:
        out.append(f"{where}: carries a connection id but is not account scoped")
    if p.scope == ACCOUNT_SCOPE and not has_connection:
        out.append(f"{where}: claims account scope without a connection id in the path")
    if p.path.startswith("/auth/") and p.access != PRE_SESSION:
        out.append(f"{where}: /auth routes run before a session exists")
    if p.access == PRE_SESSION and not p.path.startswith("/auth/"):
        out.append(f"{where}: only /auth routes run before a session exists")
    if p.access == PUBLIC and p.path not in PUBLIC_PATHS:
        out.append(f"{where}: only the health and contract routes are answered without a session")
    if p.path in PUBLIC_PATHS and p.access != PUBLIC:
        out.append(f"{where}: the health and contract routes take no session")
    if p.path.startswith("/v1/") and p.path not in PUBLIC_PATHS and p.access != ACCOUNT:
        out.append(f"{where}: /v1 routes need a session unless they are public")
    return out


def drift(app: FastAPI) -> list[str]:
    """Everything that makes the declaration untrue. Empty means the table, the app and its shape agree."""
    problems: list[str] = []
    table = declared()
    if len(table) != len(POLICY):
        problems.append("POLICY lists the same method and path more than once")
    live = registered(app)
    for method, path in sorted(live - set(table)):
        problems.append(f"{method} {path} is registered but has no authorization row")
    for method, path in sorted(set(table) - live):
        problems.append(f"{method} {path} has an authorization row but is not registered")
    for p in POLICY:
        problems.extend(_shape_problems(p))
    return problems
