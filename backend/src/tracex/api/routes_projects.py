# REFERENCE SPIKE, not finished R1 work: deliberately minimal; R1 replaces or extends it. See docs/foundation/r1-boundary.md
"""Project and asset routes: create, list, get, rename, delete, and asset registration."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import Depends, FastAPI, Query
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from tracex.api import idempotency
from tracex.api.deps import Deps
from tracex.core.errors import NotFound
from tracex.core.ids import parse_id
from tracex.core.pagination import decode_cursor, page_size, paginate, ts_key
from tracex.modules.projects.restore import restore_project
from tracex.security import audit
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


def project_view(row: Any) -> ProjectOut:
    return ProjectOut(id=str(row.id), name=row.name, state=row.state, created_at=row.created_at.isoformat())


def register(app: FastAPI, d: Deps) -> None:
    limits, now, project_for, principal_dep, conn_dep = d.limits, d.now, d.project_for, d.principal_dep, d.conn_dep
    secret = d.secret

    @app.post("/v1/projects", status_code=201, response_model=ProjectOut)
    def create_project(body: ProjectIn, idempotency_key: idempotency.IdempotencyKey,
                       p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> Any:
        name = body.name.strip()
        done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="project.create",
                                 key=idempotency_key, payload={"name": name})
        if (stored := done.stored()) is not None:
            return done.replay(stored)
        row = conn.execute(
            text("INSERT INTO projects(account_id,name) VALUES (:a,:n) RETURNING id,name,state,created_at"),
            {"a": p.account_id, "n": name},
        ).one()
        audit.record(conn, event_type="project.create", outcome="allowed", actor_id=p.account_id, project_id=row.id)
        view = project_view(row)
        done.record(status_code=201, body=view.model_dump())
        return view

    @app.get("/v1/projects", response_model=ProjectListOut)
    def list_projects(p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep),
                      limit: int | None = Query(default=None, ge=1), cursor: str | None = None) -> ProjectListOut:
        size = page_size(limits, limit)
        scope = f"projects:{p.account_id}"
        after = decode_cursor(d.secret, scope, cursor, 2) if cursor else None
        rows = conn.execute(
            text("SELECT id,name,state,created_at FROM projects WHERE account_id=:a AND state='active' "
                 "AND (CAST(:ts AS timestamptz) IS NULL OR (created_at, id) > (CAST(:ts AS timestamptz), CAST(:id AS uuid))) "
                 "ORDER BY created_at, id LIMIT :l"),
            {"a": p.account_id, "l": size + 1, "ts": after[0] if after else None, "id": after[1] if after else None},
        ).all()
        page = paginate(rows, size, d.secret, scope, lambda r: [ts_key(r.created_at), str(r.id)])
        return ProjectListOut(items=[project_view(r) for r in page.rows], next_cursor=page.next_cursor)

    @app.patch("/v1/projects/{project_id}", response_model=ProjectOut)
    def rename_project(project_id: str, body: ProjectIn, idempotency_key: idempotency.IdempotencyKey,
                       p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> Any:
        proj = project_for(conn, p, project_id)
        name = body.name.strip()
        done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="project.rename",
                                 key=idempotency_key, project_id=proj.id,
                                 payload={"project_id": str(proj.id), "name": name})
        if (stored := done.stored()) is not None:
            return done.replay(stored)
        row = conn.execute(text("UPDATE projects SET name=:n, updated_at=:t WHERE id=:i RETURNING id,name,state,created_at"),
                           {"n": name, "t": now(), "i": proj.id}).one()
        audit.record(conn, event_type="project.update", outcome="allowed", actor_id=p.account_id, project_id=proj.id)
        view = project_view(row)
        done.record(status_code=200, body=view.model_dump())
        return view

    @app.get("/v1/projects/{project_id}", response_model=ProjectOut)
    def get_project(project_id: str, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> ProjectOut:
        return project_view(project_for(conn, p, project_id))

    @app.delete("/v1/projects/{project_id}", status_code=202, response_model=ProjectDeletingOut)
    def delete_project(project_id: str, idempotency_key: idempotency.IdempotencyKey,
                       p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> Any:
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
        # Access is revoked here: the project row leaves 'active' before this transaction commits, so every
        # project-scoped route answers 404 from then on. Work already queued or running is stopped in the same
        # transaction (Blueprint 06: delete stops jobs), and the purge job removes the rows and bytes later
        # (modules/projects/purge.py).
        conn.execute(text("UPDATE projects SET state='deleting', updated_at=:n WHERE id=:i"), {"n": now(), "i": row.id})
        conn.execute(
            text("UPDATE jobs SET state='cancelled', lease_until=NULL, updated_at=:n "
                 "WHERE project_id=:i AND state IN ('queued','leased')"),
            {"n": now(), "i": row.id},
        )
        conn.execute(
            text("UPDATE review_runs SET state='cancelled', ended_at=COALESCE(ended_at,:n), updated_at=:n "
                 "WHERE project_id=:i AND state NOT IN ('completed','partial','failed','cancelled')"),
            {"n": now(), "i": row.id},
        )
        audit.record(conn, event_type="project.delete", outcome="allowed", actor_id=p.account_id, project_id=row.id)
        view = ProjectDeletingOut(state="deleting")
        done.record(status_code=202, body=view.model_dump())
        return view

    @app.post("/v1/projects/{project_id}/restore", response_model=ProjectOut)
    def restore_deleted_project(project_id: str, idempotency_key: idempotency.IdempotencyKey,
                                p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> Any:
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
            row = restore_project(conn, p.account_id, target, now(), grace_seconds=limits.project_purge_grace_seconds)
        except NotFound:
            d.audit_denied("project.access", p.account_id, project_id[:64])
            raise
        audit.record(conn, event_type="project.restore", outcome="allowed", actor_id=p.account_id, project_id=row.id)
        view = project_view(row)
        done.record(status_code=200, body=view.model_dump())
        return view
