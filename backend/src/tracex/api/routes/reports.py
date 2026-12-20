"""Report exports: the stored report as JSON and as a PDF.

Both are built from the stored report body only, so neither reads a finding, a coverage row or a project row, and both
carry the download headers a browser needs to save the file under the name the report chose.
"""

from __future__ import annotations

from urllib.parse import quote

from fastapi import Depends, FastAPI, Response
from fastapi.responses import JSONResponse
from sqlalchemy import Connection

from tracex.api.deps import Deps
from tracex.modules.reviews import report
from tracex.modules.reviews.service import find_scan
from tracex.security.authorization import Principal


def _disposition(document: report.PdfDocument) -> str:
    """The download header: an ASCII name every client can save, and the project's own name beside it (IMP-03).

    RFC 6266 lets one header carry both, and RFC 5987 says how the second is spelled: ``filename*`` with the UTF-8
    charset and every character that is not an RFC 5987 attribute character percent-encoded. A client that understands
    it saves the report under the project's own name; one that does not saves it under the ASCII one.
    """
    header = f'attachment; filename="{document.filename}"'
    if document.filename_utf8:
        header += "; filename*=UTF-8''" + quote(document.filename_utf8, safe="")
    return header


def register(app: FastAPI, d: Deps) -> None:
    principal_dep, conn_dep, project_for, audit_denied = d.principal_dep, d.conn_dep, d.project_for, d.audit_denied

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/export", response_class=JSONResponse, responses={
        200: {"description": "The stored report as a JSON file, named by the header.",
              "content": {"application/json": {"schema": {"type": "object", "additionalProperties": True}}},
              "headers": {"Content-Disposition": {
                  "description": "`attachment; filename=<the report's name>`: the name the report chose for itself.",
                  "schema": {"type": "string"}}}},
    })
    def export_json(project_id: str, scan_id: str, p: Principal = Depends(principal_dep),
                    conn: Connection = Depends(conn_dep, scope="function")) -> Response:
        proj = project_for(conn, p, project_id)
        v = find_scan(conn, proj.id, scan_id)
        # Built from the stored report only: no findings or coverage table is read here.
        document = report.export(conn, project_id=proj.id, run_id=v.run_id, public_state=v.state,
                                 review_id=v.review_id, actor_id=p.account_id, audit_denied=audit_denied)
        # The bytes the export recorded, sent unchanged: re-encoding here would make the recorded digest the digest of
        # a file nobody received (ERR-15).
        return Response(content=document.content, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{document.filename}"'})

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/report.pdf", response_class=Response, responses={
        200: {"description": "The stored report laid out as a PDF, named by the header.",
              "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}},
              "headers": {"Content-Disposition": {
                  "description": "`attachment; filename=<the report's name>.pdf`: the name the report chose for itself.",
                  "schema": {"type": "string"}}}},
    })
    def export_pdf(project_id: str, scan_id: str, p: Principal = Depends(principal_dep),
                   conn: Connection = Depends(conn_dep, scope="function")) -> Response:
        proj = project_for(conn, p, project_id)
        v = find_scan(conn, proj.id, scan_id)
        # The same stored body the JSON export reads, laid out on paper: no finding, coverage or project row is read.
        document = report.pdf(conn, project_id=proj.id, run_id=v.run_id, public_state=v.state,
                              review_id=v.review_id, actor_id=p.account_id, audit_denied=audit_denied, store=d.store)
        return Response(content=document.content, media_type="application/pdf",
                        headers={"Content-Disposition": _disposition(document)})
