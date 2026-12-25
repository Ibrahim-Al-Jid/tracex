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
from tracex.infrastructure.render import sarif
from tracex.modules.reviews import report
from tracex.modules.reviews.service import find_scan
from tracex.security import audit
from tracex.security.authorization import Principal

#: The answers the three exports share, because all three read the same stored report: `modules/reviews/report.py`
#: refuses with these codes before any bytes are produced, and the codes are what a client branches on. Declared here
#: rather than left out, so the published document names the refusal a caller can meet instead of offering only 200.
_NO_STORED_REPORT: dict[int | str, dict[str, str]] = {
    409: {"description": "The scan has no report to serve: `report_not_ready` while it is queued or running, "
                         "`no_report` when it finished without one, and `report_storage_unsupported` when the stored "
                         "body is in a shape this build cannot read. Nothing is served and nothing is recorded as "
                         "exported."},
}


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
        **_NO_STORED_REPORT,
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
        **_NO_STORED_REPORT,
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

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/report.sarif", response_class=Response, responses={
        200: {"description": "The stored report as a SARIF 2.1.0 document, named `tracex-<review id>.sarif`: the review id, so a saved file can be matched to the review it came from.",
              "content": {"application/sarif+json": {"schema": {"type": "object", "additionalProperties": True}}},
              "headers": {"Content-Disposition": {
                  "description": "`attachment; filename=tracex-<review id>.sarif`: the review id, so a saved file can be matched to the review it came from.",
                  "schema": {"type": "string"}}}},
        **_NO_STORED_REPORT,
    })
    def export_sarif(project_id: str, scan_id: str, p: Principal = Depends(principal_dep),
                     conn: Connection = Depends(conn_dep, scope="function")) -> Response:
        proj = project_for(conn, p, project_id)
        v = find_scan(conn, proj.id, scan_id)
        # The stored body and nothing else: the renderer takes the body string, so no findings row is reachable here.
        body, _digest = report.load_report(conn, project_id=proj.id, run_id=v.run_id, public_state=v.state,
                                          audit_denied=audit_denied, actor_id=p.account_id,
                                          target=str(v.review_id))
        content = sarif.render_body(body)
        audit.record(conn, event_type="scan.export_sarif", outcome="allowed", actor_id=p.account_id,
                     project_id=proj.id, target_id=str(v.review_id))
        report.record_export(conn, project_id=proj.id, run_id=v.run_id, fmt="sarif", actor_id=p.account_id,
                             document=content)
        filename = f"tracex-{v.review_id}.sarif"
        return Response(content=content, media_type="application/sarif+json",
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})
