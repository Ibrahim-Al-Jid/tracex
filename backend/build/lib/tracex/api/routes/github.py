"""GitHub installation routes (CTR-006). Read-only: nothing here writes to GitHub."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.parse import urlencode

from fastapi import Depends, FastAPI, Path, Query
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from tracex.api import idempotency
from tracex.api.deps import Deps
from tracex.core.errors import DomainError, Unavailable
from tracex.core.pagination import decode_cursor, page_size, paginate, ts_key
from tracex.modules.assets import service as assets
from tracex.modules.github_intake import flow, oauth, service
from tracex.modules.github_intake.client import AccessRevoked, GitHubClient, GitHubUnavailable
from tracex.modules.github_intake.flow import (
    GITHUB_INSTALL_URL,
    INSTALL_CALLBACK_PATH,
    intake_url,
    web_base,
)
from tracex.security.authorization import Principal


class InstallationIn(BaseModel):
    installation_id: str = Field(min_length=1, max_length=20, pattern=r"^[0-9]+$")


class InstallationOut(BaseModel):
    id: str
    installation_id: str
    permissions: dict[str, str]
    state: str
    created_at: str


class InstallationListOut(BaseModel):
    items: list[InstallationOut]
    next_cursor: str | None


class RepositoryOut(BaseModel):
    repository_id: int
    full_name: str
    private: bool
    default_branch: str


class RepositoryListOut(BaseModel):
    items: list[RepositoryOut]


class AvailableInstallationOut(BaseModel):
    """One installation this account may connect.

    There is no field that says an installation is held by another account: an installation this account cannot use is
    not listed at all, so it cannot be told apart from one that does not exist (ERR-04).
    """
    installation_id: str
    #: The GitHub account the installation belongs to (login, and User or Organization), so a picker can name it.
    account_login: str | None
    account_type: str | None
    permissions: dict[str, str]
    suspended: bool
    registered: bool
    read_only: bool


class AvailableInstallationListOut(BaseModel):
    items: list[AvailableInstallationOut]


class RefsOut(BaseModel):
    repository: str
    branches: list[str]
    tags: list[str]


class ResolvedRefOut(BaseModel):
    repository: str
    ref: str
    commit: str
    #: When the commit was committed, ISO-8601 as GitHub reports it. Optional: a payload without a date reports none.
    committed_at: str | None


class IntakeIn(BaseModel):
    asset_id: str
    github_connection_id: str
    repository: str = Field(min_length=3, max_length=140, pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
    ref: str | None = Field(default=None, min_length=1, max_length=200, pattern=r"^[A-Za-z0-9._/-]+$")


class IntakeOut(BaseModel):
    artifact_id: str
    artifact_version_id: str
    reused: bool
    repository: str
    commit: str
    ref: str


def register(app: FastAPI, d: Deps, client: GitHubClient, verify_principal_dep: Callable[..., Principal], *,
             trusted_client: bool = False) -> None:
    principal_dep, conn_dep = d.principal_dep, d.conn_dep
    settings = d.settings
    oauth_enabled = bool(settings.github_app_client_id and settings.github_app_client_secret.get_secret_value())
    # An injected client can exercise intake without GitHub credentials. Public deployments always require OAuth.
    legacy = trusted_client and not oauth_enabled

    def redirect(url: str) -> RedirectResponse:
        return RedirectResponse(url, status_code=302, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})

    @app.get("/v1/github/install/start", status_code=302, response_class=RedirectResponse, responses={
        302: {"description": "Send the browser to GitHub, or back to the intake screen when the App is not configured.",
              "headers": {"Location": {"description": "Where the browser goes next.", "schema": {"type": "string"}}}},
    })
    def install_start(project_id: str | None = Query(default=None, min_length=1, max_length=64),
                      p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> RedirectResponse:
        """Send the browser to GitHub to install the App, carrying a state only this session can answer for.

        The state is random and only its hash is kept, on the session row that started the flow, so the callback can
        tell a return that belongs to this session from one that does not, and a state is spent when it is used. The
        project id is kept with it only to send the browser back to the screen it came from, and it is checked to be the
        caller's before it is kept.
        """
        if project_id is not None:
            d.project_for(conn, p, project_id)
        base = web_base(settings)
        slug = settings.github_app_slug.strip()
        if not settings.github_enabled or not slug or not (oauth_enabled or legacy):
            if project_id is None and legacy:
                raise Unavailable("GitHub is not configured.")
            return redirect(intake_url(base, project_id, error="github_not_configured"))
        if legacy:
            state = flow.save_state(conn, session_id=p.session_id, project_id=project_id, now=d.now())
            return redirect(GITHUB_INSTALL_URL.format(slug=slug) + "?" + urlencode({"state": state}))
        state = flow.save_state(conn, session_id=p.session_id, project_id=project_id, now=d.now(), phase="authorize.")
        return redirect(oauth.authorization_url(settings, base + INSTALL_CALLBACK_PATH, state, d.secret))

    @app.get(INSTALL_CALLBACK_PATH, status_code=302, response_class=RedirectResponse, responses={
        302: {"description": "Send the browser back to the intake screen, with the outcome of the installation. A "
                             "refusal carries a reason in the `github_error` query parameter; "
                             "`github_personal_installation_missing` means the signed-in user has no installation this "
                             "account can use, personal or organizational.",
              "headers": {"Location": {"description": "Where the browser goes next.", "schema": {"type": "string"}}}},
    })
    def install_callback(state: str = Query(min_length=1, max_length=200),
                         setup_action: str = Query(default="install", max_length=20),
                         installation_id: str | None = Query(default=None, max_length=20),
                         code: str | None = Query(default=None, max_length=512),
                         error: str | None = Query(default=None, max_length=200),
                         p: Principal = Depends(verify_principal_dep)) -> RedirectResponse:
        """Register the installation GitHub just made and put the browser back on the intake screen.

        The state GitHub returns is compared against the one this session was issued, and it has to be young enough to
        still be the flow the user is in. The three columns are cleared first, so a replayed callback finds nothing to
        match and registers nothing twice. A refusal from the read-only rule is sent back to the screen as a reason
        rather than shown as an API error, because a browser arrives here and a person is looking at it.
        """
        # Each step that touches the database is its own short transaction, and GitHub is called with none open: the
        # OAuth exchange and the installation lookup are network round trips, and a transaction held across them sits
        # idle until PostgreSQL terminates the session at the deployment's bound (ERR-24). The caller is signed in on a
        # connection that is closed before the handler runs, for the same reason: `principal_dep` holds one for the
        # whole request. Spending the state is committed on its own, so a replay finds nothing to match even when a
        # later step fails.
        with d.engine.begin() as conn:
            project_id, failure = flow.take_state(conn, session_id=p.session_id, state=state, now=d.now())
        base = web_base(settings)
        if failure is not None:
            # A browser arrives here, not an API client: every outcome is a redirect to the screen with a reason it can
            # show, and the state is already spent either way.
            return redirect(intake_url(base, project_id, error=failure))
        if setup_action == "request":
            # An organisation that approves installs by request answers before the installation exists: there is
            # nothing to register yet, and the screen says the request is waiting rather than showing a connection.
            return redirect(intake_url(base, project_id, error="github_install_requested"))
        if not legacy:
            if not oauth_enabled:
                return redirect(intake_url(base, project_id, error="github_not_configured"))
            if error:
                return redirect(intake_url(base, project_id, error="github_authorization_denied"))
            callback = base + INSTALL_CALLBACK_PATH
            if state.startswith("install."):
                with d.engine.begin() as conn:
                    state = flow.save_state(conn, session_id=p.session_id, project_id=project_id, now=d.now(),
                                            phase="finish.", installation_id=installation_id)
                return redirect(oauth.authorization_url(settings, callback, state, d.secret))
            if not code:
                return redirect(intake_url(base, project_id, error="github_install_incomplete"))
            try:
                installation_id = oauth.personal_installation(settings, callback, code, state, d.secret,
                                                              flow.installation_from_state(state))
            except GitHubUnavailable:
                return redirect(intake_url(base, project_id, error="github_authorization_failed"))
            if installation_id is None and state.startswith("authorize."):
                with d.engine.begin() as conn:
                    state = flow.save_state(conn, session_id=p.session_id, project_id=project_id, now=d.now(),
                                            phase="install.")
                slug = settings.github_app_slug.strip()
                return redirect(GITHUB_INSTALL_URL.format(slug=slug) + "?" + urlencode({"state": state}))
            if installation_id is None:
                return redirect(intake_url(base, project_id, error="github_personal_installation_missing"))
        if setup_action not in {"install", "update"} or not installation_id or not installation_id.isascii() or not installation_id.isdigit():
            return redirect(intake_url(base, project_id, error="github_install_incomplete"))
        try:
            found = service.fetch_installation(client, installation_id)
        except DomainError as exc:
            return redirect(intake_url(base, project_id, error=exc.code))
        with d.engine.begin() as conn:
            connection = service.store_installation(conn, p.account_id, installation_id, found)
        return redirect(intake_url(base, project_id, connection_id=str(connection.id)))

    @app.post("/v1/github/installations", status_code=201, response_model=InstallationOut)
    def register_installation(body: InstallationIn, idempotency_key: idempotency.IdempotencyKey,
                              p: Principal = Depends(verify_principal_dep)) -> Any:
        """Register an installation by its numeric id, for a trusted client only.

        A number is not proof of ownership: the App's own credentials can read every installation it has, so anyone
        with a session and a number could connect someone else's installation. Ownership is proved by the App flow
        (ADR-046), so this route answers 503 in a deployment that has it configured and stays for the tests and for a
        local client injected without GitHub credentials.
        """
        if not legacy:
            raise Unavailable("Connect your GitHub account through the GitHub App.")
        def checked(conn: Connection) -> Any:
            done = idempotency.begin(conn, secret=d.secret, account_id=p.account_id,
                                     action="github_connection.register", key=idempotency_key,
                                     payload={"installation_id": body.installation_id})
            return done, done.stored()

        # The same three short transactions as the intake route: the key is read, GitHub is asked with no transaction
        # open, then the key is taken again and the answer is stored (ERR-24).
        with d.engine.begin() as conn:
            done, stored = checked(conn)
            if stored is not None:
                return done.replay(stored)
        found = service.fetch_installation(client, body.installation_id)
        with d.engine.begin() as conn:
            done, stored = checked(conn)
            if stored is not None:
                return done.replay(stored)
            row = service.store_installation(conn, p.account_id, body.installation_id, found)
            out = service.view(row)
            done.record(status_code=201, body=out)
            return out

    @app.get("/v1/github/installations", response_model=InstallationListOut)
    def list_installations(p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function"),
                           limit: int | None = Query(default=None, ge=1), cursor: str | None = None) -> dict[str, Any]:
        size = page_size(d.limits, limit)
        scope = f"github-installations:{p.account_id}"
        after = decode_cursor(d.secret, scope, cursor, 2) if cursor else None
        rows = conn.execute(
            text("SELECT id, install_id, permissions, state, created_at FROM github_connections WHERE account_id=:a "
                 "AND (CAST(:ts AS timestamptz) IS NULL OR (created_at, id) > (CAST(:ts AS timestamptz), CAST(:id AS uuid))) "
                 "ORDER BY created_at, id LIMIT :l"),
            {"a": p.account_id, "l": size + 1, "ts": after[0] if after else None, "id": after[1] if after else None}).all()
        page = paginate(rows, size, d.secret, scope, lambda r: [ts_key(r.created_at), str(r.id)])
        return {"items": [service.view(r) for r in page.rows], "next_cursor": page.next_cursor}

    @app.get("/v1/github/available-installations", response_model=AvailableInstallationListOut)
    def available_installations(p: Principal = Depends(principal_dep),
                                conn: Connection = Depends(conn_dep, scope="function")) -> dict[str, Any]:
        """What the App can see on GitHub, so the screen offers a list instead of asking for a numeric id."""
        # Listing the App's installations is a GitHub round trip made on the account's behalf: it spends the account's
        # provider bucket, so one account cannot drive GitHub's limit for everyone else (IMP-46).
        d.limiter.check("provider_call", str(p.account_id))
        return {"items": service.available_installations(conn, client, p.account_id)}

    @app.get("/v1/github/installations/{github_connection_id}/repositories", response_model=RepositoryListOut)
    def list_repositories(github_connection_id: str, p: Principal = Depends(principal_dep),
                          conn: Connection = Depends(conn_dep, scope="function")) -> dict[str, Any]:
        repos = service.repositories(conn, client, p.account_id, github_connection_id)
        return {"items": [{"repository_id": r.repository_id, "full_name": r.full_name, "private": r.private,
                           "default_branch": r.default_branch} for r in repos]}

    @app.get("/v1/github/installations/{github_connection_id}/repositories/{owner}/{name}/refs",
             response_model=RefsOut)
    def list_refs(github_connection_id: str,
                  owner: str = Path(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.-]+$"),
                  name: str = Path(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.-]+$"),
                  p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> dict[str, Any]:
        """The branches and tags of one granted repository, so the screen offers them rather than a blank box."""
        full_name = f"{owner}/{name}"
        listing = service.refs(conn, client, p.account_id, github_connection_id, full_name)
        return {"repository": full_name, "branches": list(listing.branches), "tags": list(listing.tags)}

    @app.get("/v1/github/installations/{github_connection_id}/repositories/{owner}/{name}/resolve",
             response_model=ResolvedRefOut)
    def resolve_ref(github_connection_id: str,
                    owner: str = Path(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.-]+$"),
                    name: str = Path(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.-]+$"),
                    ref: str = Query(default="HEAD", min_length=1, max_length=200, pattern=r"^[A-Za-z0-9._/-]+$"),
                    p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> dict[str, Any]:
        """The immutable commit a branch, tag or commit id names right now: what the screen shows before Start."""
        full_name = f"{owner}/{name}"
        resolved = service.resolve_ref(conn, client, p.account_id, github_connection_id, full_name, ref)
        return {"repository": full_name, "ref": ref, "commit": resolved.commit,
                "committed_at": resolved.committed_at}

    @app.post("/v1/projects/{project_id}/github-intakes", status_code=201, response_model=IntakeOut)
    def import_repository(project_id: str, body: IntakeIn, idempotency_key: idempotency.IdempotencyKey,
                          p: Principal = Depends(verify_principal_dep)) -> Any:
        """Read one granted repository at one commit into the project, as an artifact a scan can run against.

        Three short transactions around the GitHub fetch, so no database transaction waits on GitHub: (1) check the
        caller's project, asset and installation and look up the idempotency key; (2) fetch, with no connection held;
        (3) take the key's lock again, re-check, store and record. Two requests with one key can both fetch; the lock
        in (3) lets one write and replays the other.
        """
        payload = {"asset_id": body.asset_id, "connection": body.github_connection_id, "repository": body.repository,
                   "ref": body.ref}

        def checked(conn: Connection) -> tuple[Any, Any, Any, Any]:
            proj = d.project_for(conn, p, project_id)
            asset = assets.owned(conn, project_id=proj.id, asset_id=body.asset_id)
            done = idempotency.begin(conn, secret=d.secret, account_id=p.account_id, action="github_intake.import",
                                     key=idempotency_key, project_id=proj.id,
                                     payload={**payload, "asset_id": str(asset.asset_id)})
            return proj, asset, done, done.stored()

        with d.engine.begin() as conn:
            proj, asset, done, stored = checked(conn)
            if stored is not None:
                return done.replay(stored)
            installation = service.open_installation(conn, p.account_id, body.github_connection_id)
        wanted = body.ref or "HEAD"
        try:
            snapshot = service.read_snapshot(client, d.limits, install_id=installation.install_id,
                                             full_name=body.repository, wanted=wanted)
        except AccessRevoked:
            with d.engine.begin() as conn:  # the answer is the record: commit it, then answer
                service.mark_revoked(conn, p.account_id, installation.id)
            raise service.GitHubAccessRevoked("GitHub no longer gives TraceX access to this installation.") from None
        with d.engine.begin() as conn:
            proj, asset, done, stored = checked(conn)
            if stored is not None:
                return done.replay(stored)
            installation = service.open_installation(conn, p.account_id, body.github_connection_id)
            out = service.store_snapshot(conn, d.store, account_id=p.account_id, project_id=proj.id,
                                         asset_id=asset.asset_id, row=installation, full_name=body.repository,
                                         wanted=wanted, snapshot=snapshot)
            done.record(status_code=201, body=out)
            return out
