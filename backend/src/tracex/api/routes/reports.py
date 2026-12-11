"""Report exports: the stored report as JSON and as a PDF.

Both are built from the stored report body only, so neither reads a finding, a coverage row or a project row, and both
carry the download headers a browser needs to save the file under the name the report chose.
"""

from __future__ import annotations

import json

from fastapi import Depends, FastAPI, Response
from fastapi.responses import JSONResponse
from sqlalchemy import Connection

from tracex.api.deps import Deps
from tracex.modules.reviews import report
from tracex.modules.reviews.service import find_scan
from tracex.security.authorization import Principal


def register(app: FastAPI, d: Deps) -> None:
    principal_dep, conn_dep, project_for, audit_denied = d.principal_dep, d.conn_dep, d.project_for, d.audit_denied

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/export", response_class=JSONResponse)
    def export_json(project_id: str, scan_id: str, p: Principal = Depends(principal_dep),
                    conn: Connection = Depends(conn_dep, scope="function")) -> Response:
        proj = project_for(conn, p, project_id)
        v = find_scan(conn, proj.id, scan_id)
        # Built from the stored report only: no findings or coverage table is read here.
        document = report.export(conn, project_id=proj.id, run_id=v.run_id, public_state=v.state,
                                 review_id=v.review_id, actor_id=p.account_id, audit_denied=audit_denied)
        return Response(content=json.dumps(document.content, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                        media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{document.filename}"'})

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/report.pdf")
    def export_pdf(project_id: str, scan_id: str, p: Principal = Depends(principal_dep),
                   conn: Connection = Depends(conn_dep, scope="function")) -> Response:
        proj = project_for(conn, p, project_id)
        v = find_scan(conn, proj.id, scan_id)
        # The same stored body the JSON export reads, laid out on paper: no finding, coverage or project row is read.
        document = report.pdf(conn, project_id=proj.id, run_id=v.run_id, public_state=v.state,
                              review_id=v.review_id, actor_id=p.account_id, audit_denied=audit_denied, store=d.store)
        return Response(content=document.content, media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{document.filename}"'})
