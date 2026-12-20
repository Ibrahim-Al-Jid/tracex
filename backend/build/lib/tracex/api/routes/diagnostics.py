"""The tools a review ran, and what each of them said.

A finding is a summary of what a tool reported. When a developer disputes one, the answer is the tool's own output,
which the run keeps for the retention window its limits declare. These routes serve that record: no finding, no coverage
row and no report body is read here.
"""

from __future__ import annotations

from typing import Any

from fastapi import Depends, FastAPI, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from sqlalchemy import Connection, text

from tracex.api.deps import Deps
from tracex.core.errors import NotFound, Unavailable
from tracex.core.ids import parse_id
from tracex.infrastructure.storage.objects import ObjectStore, ObjectStoreError, ObjectUnavailable
from tracex.modules.reviews.service import find_scan
from tracex.security.authorization import Principal


class ToolRunOut(BaseModel):
    tool_run_id: str
    tool_id: str
    tool_version: str
    state: str
    raw_available: bool  # false once the retention window has passed, or when the tool wrote nothing
    created_at: str


class ToolRunListOut(BaseModel):
    items: list[ToolRunOut]


def tool_runs(conn: Connection, *, project_id: Any, run_id: Any) -> list[dict[str, Any]]:
    """Every tool the run started, in the order it started them."""
    rows = conn.execute(
        text("SELECT id, tool_id, tool_version, state, raw_output_ref, created_at FROM tool_runs "
             "WHERE project_id=:p AND run_id=:r ORDER BY created_at, id"), {"p": project_id, "r": run_id}).all()
    return [{"tool_run_id": str(row.id), "tool_id": row.tool_id, "tool_version": row.tool_version,
             "state": row.state, "raw_available": row.raw_output_ref is not None,
             "created_at": row.created_at.isoformat()} for row in rows]


def raw_output(conn: Connection, store: ObjectStore, *, project_id: Any, run_id: Any, tool_run_id: str) -> bytes:
    """The output one tool run kept, or 404 when it kept none."""
    parsed = parse_id(tool_run_id)
    if parsed is None:
        raise NotFound()
    ref = conn.execute(
        text("SELECT raw_output_ref FROM tool_runs WHERE id=:i AND project_id=:p AND run_id=:r"),
        {"i": parsed, "p": project_id, "r": run_id}).scalar()
    if not isinstance(ref, str) or "@" not in ref:
        raise NotFound()
    key, _, version = ref.partition("@")
    try:
        return store.get(key, version)
    except ObjectUnavailable as exc:
        # The store could not answer. That is not the record being gone: answering 404 would tell a reader the output
        # was purged, and they would stop looking for something that is still there.
        raise Unavailable("The object store could not be read. Try again.") from exc
    except ObjectStoreError as exc:
        # The object is gone while the row still names it: a purge that ran ahead of the reference being cleared. The
        # record is not there, which is a 404 for a reader, not a server error.
        raise NotFound() from exc


def register(app: FastAPI, d: Deps) -> None:
    principal_dep, conn_dep, project_for, store = d.principal_dep, d.conn_dep, d.project_for, d.store

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/tools", response_model=ToolRunListOut)
    def list_tools(project_id: str, scan_id: str, p: Principal = Depends(principal_dep),
                   conn: Connection = Depends(conn_dep, scope="function")) -> dict[str, Any]:
        proj = project_for(conn, p, project_id)
        scan = find_scan(conn, proj.id, scan_id)
        return {"items": tool_runs(conn, project_id=proj.id, run_id=scan.run_id)}

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/tools/{tool_run_id}/output",
             response_class=PlainTextResponse)
    def tool_output(project_id: str, scan_id: str, tool_run_id: str, p: Principal = Depends(principal_dep),
                    conn: Connection = Depends(conn_dep, scope="function")) -> Response:
        proj = project_for(conn, p, project_id)
        scan = find_scan(conn, proj.id, scan_id)
        body = raw_output(conn, store, project_id=proj.id, run_id=scan.run_id, tool_run_id=tool_run_id)
        # The bytes are what the tool wrote, scrubbed and bounded when the run kept them: text, not a parsed document.
        return Response(content=body, media_type="text/plain; charset=utf-8")
