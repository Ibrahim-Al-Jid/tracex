"""GitHub installation routes (CTR-006). Read-only: nothing here writes to GitHub."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import Depends, FastAPI, Path, Query
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from tracex.api import idempotency
from tracex.api.deps import Deps
from tracex.core.pagination import decode_cursor, page_size, paginate, ts_key
from tracex.modules.assets import service as assets
from tracex.modules.github_intake import service
from tracex.modules.github_intake.client import AccessRevoked, GitHubClient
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
    installation_id: str
    #: The GitHub account the installation belongs to (login, and User or Organization), so a picker can name it.
    account_login: str | None
    account_type: str | None
    permissions: dict[str, str]
    suspended: bool
    registered: bool
    claimed: bool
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


def register(app: FastAPI, d: Deps, client: GitHubClient, verify_principal_dep: Callable[..., Principal]) -> None:
    principal_dep, conn_dep = d.principal_dep, d.conn_dep

    @app.post("/v1/github/installations", status_code=201, response_model=InstallationOut)
    def register_installation(body: InstallationIn, idempotency_key: idempotency.IdempotencyKey,
                              p: Principal = Depends(verify_principal_dep),
                              conn: Connection = Depends(conn_dep, scope="function")) -> Any:
        done = idempotency.begin(conn, secret=d.secret, account_id=p.account_id, action="github_connection.register",
                                 key=idempotency_key, payload={"installation_id": body.installation_id})
        if (stored := done.stored()) is not None:
            return done.replay(stored)
        row = service.register_installation(conn, client, p.account_id, body.installation_id)
        out = service.view(row)
        done.record(status_code=201, body=out)
        return out

    @app.get("/v1/github/installations", response_model=InstallationListOut)
    def list_installations(p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep),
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
                                conn: Connection = Depends(conn_dep)) -> dict[str, Any]:
        """What the App can see on GitHub, so the screen offers a list instead of asking for a numeric id."""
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
                  p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> dict[str, Any]:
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
                    p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> dict[str, Any]:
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
