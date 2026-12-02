# REFERENCE SPIKE, not finished R1 work: deliberately minimal; R1 replaces or extends it. See docs/foundation/r1-boundary.md
"""Project and asset routes: create, list, get, rename, delete, and asset registration."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import Depends, FastAPI, Query
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from tracex.api.deps import Deps
from tracex.core.pagination import decode_cursor, page_size, paginate, ts_key
from tracex.security import audit
from tracex.security.authorization import Principal

log = logging.getLogger("tracex.api")
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


def project_view(row: Any) -> dict[str, Any]:
    return {"id": str(row.id), "name": row.name, "state": row.state, "created_at": row.created_at.isoformat()}


def register(app: FastAPI, d: Deps) -> None:
    limits, now, project_for, principal_dep, conn_dep = d.limits, d.now, d.project_for, d.principal_dep, d.conn_dep

    @app.post("/v1/projects", status_code=201)
    def create_project(body: ProjectIn, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> dict[str, Any]:
        row = conn.execute(
            text("INSERT INTO projects(account_id,name) VALUES (:a,:n) RETURNING id,name,state,created_at"),
            {"a": p.account_id, "n": body.name.strip()},
        ).one()
        audit.record(conn, event_type="project.create", outcome="allowed", actor_id=p.account_id, project_id=row.id)
        return project_view(row)

    @app.get("/v1/projects")
    def list_projects(p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep),
                      limit: int | None = Query(default=None, ge=1), cursor: str | None = None) -> dict[str, Any]:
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
        return {"items": [project_view(r) for r in page.rows], "next_cursor": page.next_cursor}

    @app.patch("/v1/projects/{project_id}")
    def rename_project(project_id: str, body: ProjectIn, p: Principal = Depends(principal_dep),
                       conn: Connection = Depends(conn_dep)) -> dict[str, Any]:
        proj = project_for(conn, p, project_id)
        row = conn.execute(text("UPDATE projects SET name=:n, updated_at=:t WHERE id=:i RETURNING id,name,state,created_at"),
                           {"n": body.name.strip(), "t": now(), "i": proj.id}).one()
        audit.record(conn, event_type="project.update", outcome="allowed", actor_id=p.account_id, project_id=proj.id)
        return project_view(row)

    @app.get("/v1/projects/{project_id}")
    def get_project(project_id: str, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> dict[str, Any]:
        return project_view(project_for(conn, p, project_id))

    @app.delete("/v1/projects/{project_id}", status_code=202)
    def delete_project(project_id: str, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> dict[str, str]:
        row = project_for(conn, p, project_id)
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
        return {"state": "deleting"}
