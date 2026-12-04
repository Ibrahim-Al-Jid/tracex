"""GitHub installation routes (CTR-006). Read-only: nothing here writes to GitHub."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import Depends, FastAPI, Query
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from tracex.api import idempotency
from tracex.api.deps import Deps
from tracex.core.pagination import decode_cursor, page_size, paginate, ts_key
from tracex.modules.github_intake import service
from tracex.modules.github_intake.client import GitHubClient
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

    @app.get("/v1/github/installations/{github_connection_id}/repositories", response_model=RepositoryListOut)
    def list_repositories(github_connection_id: str, p: Principal = Depends(principal_dep),
                          conn: Connection = Depends(conn_dep, scope="function")) -> dict[str, Any]:
        repos = service.repositories(conn, client, p.account_id, github_connection_id)
        return {"items": [{"repository_id": r.repository_id, "full_name": r.full_name, "private": r.private,
                           "default_branch": r.default_branch} for r in repos]}
