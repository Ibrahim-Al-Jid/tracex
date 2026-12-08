# Foundation 0 reference slice extended in Phase 1. See docs/foundation/phase-boundary.md
"""Project routes: create, list, get, rename, delete, and restore. The domain is in ``modules/projects/service.py``."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import Depends, FastAPI, Query
from pydantic import BaseModel, Field
from sqlalchemy import Connection

from tracex.api import idempotency
from tracex.api.deps import Deps
from tracex.core.errors import NotFound
from tracex.core.ids import parse_id
from tracex.core.pagination import page_size
from tracex.modules.projects import service
from tracex.security.authorization import Principal

log = logging.getLogger("tracex.api")
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class ProjectOut(BaseModel):
    id: str
    name: str
    state: str
    created_at: str


class ProjectListOut(BaseModel):
    items: list[ProjectOut]
    next_cursor: str | None


class ProjectDeletingOut(BaseModel):
    state: str


def project_view(project: service.Project) -> ProjectOut:
    return ProjectOut(id=str(project.project_id), name=project.name, state=project.state,
                      created_at=project.created_at.isoformat())


def register(app: FastAPI, d: Deps) -> None:
    limits, now, project_for, principal_dep, conn_dep = d.limits, d.now, d.project_for, d.principal_dep, d.conn_dep
    secret = d.secret

    @app.post("/v1/projects", status_code=201, response_model=ProjectOut)
    def create_project(body: ProjectIn, idempotency_key: idempotency.IdempotencyKey,
                       p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> Any:
        name = body.name.strip()
        done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="project.create",
                                 key=idempotency_key, payload={"name": name})
        if (stored := done.stored()) is not None:
            return done.replay(stored)
        view = project_view(service.create(conn, account_id=p.account_id, name=name))
        done.record(status_code=201, body=view.model_dump())
        return view

    @app.get("/v1/projects", response_model=ProjectListOut)
    def list_projects(p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function"),
                      limit: int | None = Query(default=None, ge=1), cursor: str | None = None) -> ProjectListOut:
        projects, next_cursor = service.page(conn, account_id=p.account_id, size=page_size(limits, limit),
                                             cursor=cursor, secret=secret)
        return ProjectListOut(items=[project_view(project) for project in projects], next_cursor=next_cursor)

    @app.patch("/v1/projects/{project_id}", response_model=ProjectOut)
    def rename_project(project_id: str, body: ProjectIn, idempotency_key: idempotency.IdempotencyKey,
                       p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> Any:
        proj = project_for(conn, p, project_id)
        name = body.name.strip()
        done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="project.rename",
                                 key=idempotency_key, project_id=proj.id,
                                 payload={"project_id": str(proj.id), "name": name})
        if (stored := done.stored()) is not None:
            return done.replay(stored)
        view = project_view(service.rename(conn, project_id=proj.id, name=name, now=now(), actor_id=p.account_id))
        done.record(status_code=200, body=view.model_dump())
        return view

    @app.get("/v1/projects/{project_id}", response_model=ProjectOut)
    def get_project(project_id: str, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> ProjectOut:
        return project_view(service.as_project(project_for(conn, p, project_id)))

    @app.delete("/v1/projects/{project_id}", status_code=202, response_model=ProjectDeletingOut)
    def delete_project(project_id: str, idempotency_key: idempotency.IdempotencyKey,
                       p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> Any:
        # The replay is answered before the project lookup: a deleted project is no longer active, so a retry
        # of a successful delete returns the first result rather than a 404. Records are per account, so this
        # read reveals nothing about another account's project.
        target = parse_id(project_id)
        done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="project.delete",
                                 key=idempotency_key, project_id=target,
                                 payload={"project_id": str(target)}) if target else None
        if done is not None and (stored := done.stored()) is not None:
            return done.replay(stored)
        row = project_for(conn, p, project_id)
        if done is None:  # an unparseable id can only be a 404, raised above
            raise NotFound()
        # Access is revoked, the queued work stopped and the audit entry written in one transaction, in that order:
        # modules/projects/service.py:delete. The purge job removes the rows and bytes later (modules/projects/purge.py).
        service.delete(conn, project_id=row.id, now=now(), actor_id=p.account_id)
        view = ProjectDeletingOut(state="deleting")
        done.record(status_code=202, body=view.model_dump())
        return view

    @app.post("/v1/projects/{project_id}/restore", response_model=ProjectOut)
    def restore_deleted_project(project_id: str, idempotency_key: idempotency.IdempotencyKey,
                                p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> Any:
        """Bring a deleted project back while its restore window is open (ADR-019).

        A project that is not the caller's, never existed or is already purged is the same 404 every project
        route gives. The caller's own deleted project whose window has closed is 410 ``restore_window_closed``.
        """
        target = parse_id(project_id)
        if target is None:
            raise NotFound()
        done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="project.restore",
                                 key=idempotency_key, project_id=target, payload={"project_id": str(target)})
        if (stored := done.stored()) is not None:
            return done.replay(stored)
        try:
            project = service.restore(conn, account_id=p.account_id, project_id=target, now=now(),
                                      grace_seconds=limits.project_purge_grace_seconds)
        except NotFound:
            d.audit_denied("project.access", p.account_id, project_id[:64])
            raise
        view = project_view(project)
        done.record(status_code=200, body=view.model_dump())
        return view
