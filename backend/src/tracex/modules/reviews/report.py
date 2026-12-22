"""Stored report access and the JSON export (A6, TRX-05).

The report row is written once in the publish transaction. The report and export routes verify the stored body and
share the same public projection. Older snippets with no redaction proof are withheld without rewriting the row.

**One serialisation, hashed once.** A document is serialised in exactly one place and the digest recorded for it is the
digest of those bytes, so a download can be matched against the row that records it (ERR-15). The export document is
built here, serialised here by ``json_bytes``, and handed to the route as bytes; the route writes them out and
serialises nothing. The stored report body follows the same rule in ``projection``: one string, hashed for
``reports.projection_digest``, served unchanged by the report route (ERR-22, Role 4's half of the rule).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, text

from tracex.core.errors import Conflict, DomainError
from tracex.infrastructure.render import pdf as report_pdf
from tracex.infrastructure.storage.checksums import sha256_bytes
from tracex.infrastructure.storage.objects import ObjectStore, ObjectStoreError, ObjectUnavailable
from tracex.modules.reviews.snippets import SNIPPET_REDACTION_VERSION
from tracex.security import audit

EXPORT_FORMAT = "tracex-export-5"
_PREFIX = "inline:"
_SEVERITIES = ("critical", "high", "medium", "low", "info", "none")
_SEVERITY_ORDER = {severity: rank for rank, severity in enumerate(_SEVERITIES)}
_LEGACY_SNIPPET_NOTICE = "Older code blocks were withheld because their redaction cannot be verified. Run a new review to view code."
#: What a served copy of a body published before report-4 says. Derived at read time and never written into the stored
#: row: the row is the document that was published, and its digest covers it (decided 21 December 2026).
_NO_DECLARED_NOTICE = ("This report predates the declared and observed sections, so it lists no declared inputs.")


def json_bytes(document: dict[str, Any]) -> bytes:
    """The one serialisation of a report document: the bytes a client receives, and the bytes its digest covers.

    Sorted keys and no insignificant whitespace, so the same document is always the same bytes and two builds cannot
    record different digests for it. ``ensure_ascii`` is off because the text is UTF-8 on the wire, which keeps a
    project name in its own script readable in the file and keeps the digest over the characters a reader sees.
    ``allow_nan`` is off because a stored body is strict JSON and a document built from it must stay strict.
    """
    return json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def store(conn: Connection, *, project_id: Any, run_id: Any, schema_version: Any, digest: str, body: str,
          report_date: Any) -> None:
    """Store one published report body, under the next number for that project and day.

    The project row is locked first so two publishes for one project serialise instead of reading the same highest
    number; the unique index on (project_id, report_date, ordinal) is the backstop. A publish that fails rolls back, so
    it consumes no number.
    """
    conn.execute(text("SELECT id FROM projects WHERE id=:p FOR UPDATE"), {"p": project_id})
    ordinal = conn.execute(
        text("SELECT coalesce(max(ordinal), 0) + 1 FROM reports WHERE project_id=:p AND report_date=:d"),
        {"p": project_id, "d": report_date}).scalar_one()
    conn.execute(  # unique per run: a duplicate publication raises instead of replacing
        text("INSERT INTO reports(project_id,run_id,schema_version,projection_digest,payload_ref,report_date,ordinal) "
             "VALUES (:p,:r,:v,:d,:ref,:rd,:o)"),
        {"p": project_id, "r": run_id, "v": schema_version, "d": digest, "ref": _PREFIX + body,
         "rd": report_date, "o": ordinal})


class ReportIntegrity(DomainError):
    code = "report_integrity"


class ReportStorageUnsupported(DomainError):
    """The stored body is in a shape this build cannot read.

    Every report this build writes holds its body inline. A row naming an object instead is a body stored by a build
    that kept it elsewhere, and answering 500 through the integrity branch would tell the reader their report was
    tampered with, which is not what happened and not what the audit event should say.
    """

    code = "report_storage_unsupported"


def _not_available(public_state: str) -> Conflict:
    if public_state in ("queued", "running"):
        return Conflict("The report is not ready yet.", code="report_not_ready")
    return Conflict("This scan finished without a report.", code="no_report")


def _public_body(body: str) -> str:
    """Project what a served copy says differently out of the already verified report, without rewriting the stored row.

    Two things are derived here and never written back: a legacy snippet is withheld because its redaction cannot be
    verified, and a body published before report-4 says that it predates the declared and observed sections. Both change
    only the served bytes, and the export names the served body's digest beside the stored row's, so the difference is
    visible rather than silent (ADR-044).
    """
    stored = json.loads(body)
    withheld = False
    for finding in stored.get("findings") or []:
        snippet = finding.get("snippet")
        if snippet is None:
            continue
        if isinstance(snippet, dict) and snippet.get("redaction_version") == SNIPPET_REDACTION_VERSION:
            continue
        finding["snippet"] = None
        finding["snippet_status"] = "redaction_unverified"
        withheld = True
    predates = "declared" not in stored and "observed" not in stored
    if not withheld and not predates:
        return body
    limitations = list(stored.get("limitations") or [])
    if withheld:
        limitations.append(_LEGACY_SNIPPET_NOTICE)
    if predates:
        limitations.append(_NO_DECLARED_NOTICE)
    stored["limitations"] = limitations
    return json.dumps(stored, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def load_report(conn: Connection, project_id: Any, run_id: Any, public_state: str, *,
                audit_denied: Callable[..., None], actor_id: uuid.UUID | None, target: str) -> tuple[str, str]:
    """Return ``(public body, stored digest)``. Raises 409 with a stable code when there is no report, and a safe 500 when
    the stored body no longer matches its digest (never recomputed, never served)."""
    row = conn.execute(text("SELECT payload_ref, projection_digest FROM reports WHERE run_id=:r AND project_id=:p"),
                       {"r": run_id, "p": project_id}).first()
    if row is None:
        raise _not_available(public_state)
    if not row.payload_ref.startswith(_PREFIX):
        audit_denied("report.storage_unsupported", actor_id, target)
        raise ReportStorageUnsupported("This report's body is stored in a shape this build cannot read.")
    body = row.payload_ref[len(_PREFIX):]
    if hashlib.sha256(body.encode()).hexdigest() != row.projection_digest:
        audit_denied("report.integrity", actor_id, target)
        raise ReportIntegrity("The stored report failed its integrity check and was not served.")
    return _public_body(body), row.projection_digest


@dataclass(frozen=True)
class ExportDocument:
    """The export as the response needs it: the bytes to serve, and the name a client saves them under.

    ``content`` is bytes rather than a document because the route must not serialise it again: whatever it wrote would
    be a second encoding of the same report, and the digest recorded beside it would no longer be the digest of what the
    client received (ERR-15).
    """

    content: bytes
    filename: str


def _is_the_recorded_pdf(content: bytes, digest: str | None) -> bool:
    """Whether these bytes are the ones the export row recorded, by the store's own digest helper.

    A missing digest is not a match: a row that recorded none cannot prove anything, and treating it as verified would
    make the check meaningless for exactly the rows it cannot cover.
    """
    return isinstance(digest, str) and bool(digest) and sha256_bytes(content) == digest


def record_export(conn: Connection, *, project_id: Any, run_id: Any, fmt: str, actor_id: uuid.UUID | None,
                  document: bytes, object_ref: str | None = None) -> None:
    """Record one delivered export: which report, which format, which bytes.

    ``object_ref`` names the report the document was built from and ``digest`` is the digest of the bytes the client
    received, so a download can be matched against what the report said at the time. The table was declared for this
    and never written; a user could not prove what they had sent to a customer.
    """
    row = conn.execute(text("SELECT id, payload_ref FROM reports WHERE project_id=:p AND run_id=:r"),
                       {"p": project_id, "r": run_id}).first()
    if row is None:  # load_report has already refused this case; the guard keeps the write honest on its own
        return
    conn.execute(
        text("INSERT INTO exports(project_id,report_id,format,object_ref,digest,actor_id) "
             "VALUES (:p,:rep,:f,:ref,:d,:a) ON CONFLICT (report_id, format) DO UPDATE SET "
             "object_ref=EXCLUDED.object_ref, digest=EXCLUDED.digest, actor_id=EXCLUDED.actor_id, created_at=now()"),
        {"p": project_id, "rep": row.id, "f": fmt, "ref": object_ref or row.payload_ref,
         "d": hashlib.sha256(document).hexdigest(), "a": actor_id})


def export(conn: Connection, *, project_id: Any, run_id: Any, public_state: str, review_id: Any,
           actor_id: uuid.UUID | None, audit_denied: Callable[..., None]) -> ExportDocument:
    """The stored report as a downloadable document, with the audit entry that records the export.

    Built from the same public report shown by the report route, without rereading findings or coverage tables.
    """
    body, digest = load_report(conn, project_id, run_id, public_state, audit_denied=audit_denied,
                               actor_id=actor_id, target=str(review_id))
    audit.record(conn, event_type="scan.export", outcome="allowed", actor_id=actor_id, project_id=project_id,
                 target_id=str(review_id))
    document = build_export(body, digest)
    # One serialisation: these bytes are recorded and these bytes are served, so the row cannot describe a file nobody
    # was given.
    content = json_bytes(document)
    record_export(conn, project_id=project_id, run_id=run_id, fmt="json", actor_id=actor_id, document=content)
    return ExportDocument(content=content, filename=f"tracex-{review_id}.json")


@dataclass(frozen=True)
class PdfDocument:
    """The report as paper: the bytes, and the names a client saves them under.

    ``filename`` is ASCII and every client can save it. ``filename_utf8`` is the same name in the project's own
    characters, for the ``filename*`` half of the header, and is None when the ASCII name already spells the project -
    a project named in Arabic downloads as its own name on a browser and as the identifier on anything that reads only
    the first one (IMP-03).
    """

    content: bytes
    filename: str
    filename_utf8: str | None = None


def pdf(conn: Connection, *, project_id: Any, run_id: Any, public_state: str, review_id: Any,
        actor_id: uuid.UUID | None, audit_denied: Callable[..., None], store: ObjectStore) -> PdfDocument:
    """The stored report as a PDF, from the same body the JSON export wraps, with its own audit entry.

    One body, two renderings: the paper cannot disagree with the JSON, and an older body without the recorded names
    renders with its identifiers and says so, because the renderer reads the body and never the live tables.

    The paper is rendered once per report and kept: the object's key carries the digest of the body it was drawn from,
    so a second download of the same report serves the stored bytes and a body that changed produces a new object. Two
    downloads of one report are then the same file, which is what a reader who forwards it to a customer assumes.
    """
    body, digest = load_report(conn, project_id, run_id, public_state, audit_denied=audit_denied,
                               actor_id=actor_id, target=str(review_id))
    audit.record(conn, event_type="scan.export_pdf", outcome="allowed", actor_id=actor_id, project_id=project_id,
                 target_id=str(review_id))
    # The number is read from the row, where publish stamped it, not counted now: a saved file keeps its name.
    ordinal = conn.execute(text("SELECT ordinal FROM reports WHERE project_id=:p AND run_id=:r"),
                           {"p": project_id, "r": run_id}).scalar_one_or_none() or 1
    parsed = json.loads(body)
    name, name_utf8 = report_pdf.file_name(parsed, ordinal), report_pdf.utf8_name(parsed, ordinal)
    key = f"projects/{project_id}/runs/report-{digest}.pdf"
    cached = conn.execute(
        text("SELECT e.object_ref, e.digest FROM exports e JOIN reports rp ON rp.id=e.report_id "
             "AND rp.project_id=e.project_id WHERE e.project_id=:p AND rp.run_id=:r AND e.format='pdf'"),
        {"p": project_id, "r": run_id}).first()
    if cached is not None and isinstance(cached.object_ref, str) and cached.object_ref.startswith(key + "@"):
        # INTERIM, until the shared verified storage read exists (ERR-18, Role 2's port): the bytes read back are
        # checked against the digest this row recorded for them, and anything else is treated as unverified rather than
        # as valid - so a truncated or replaced object is drawn again instead of being handed to a customer. The check
        # moves to the port call, in this same place, when that lands.
        try:
            content = store.get(key, cached.object_ref.rsplit("@", 1)[1])
        except ObjectUnavailable:
            # The store could not be reached. That is retryable and says nothing about the report, so it stays its own
            # answer rather than becoming "draw it again": the report is fine and a retry may well succeed.
            raise
        except ObjectStoreError:
            content = None  # the object is not there: draw it again rather than fail a download the report can answer
        if content is not None and _is_the_recorded_pdf(content, cached.digest):
            return PdfDocument(content=content, filename=name, filename_utf8=name_utf8)
    content = report_pdf.render_body(body)
    written = store.put(key, content)
    record_export(conn, project_id=project_id, run_id=run_id, fmt="pdf", actor_id=actor_id, document=content,
                  object_ref=f"{written.key}@{written.version}")
    return PdfDocument(content=content, filename=name, filename_utf8=name_utf8)


def build_export(body: str, digest: str) -> dict[str, Any]:
    """Wrap the public report, and name both digests: the stored row's and the body served."""
    stored = json.loads(body)
    public_digest = hashlib.sha256(body.encode()).hexdigest()
    findings = [
        {
            "id": entry.get("finding_id"),
            "title": entry.get("weakness_name") or entry.get("weakness_id"),
            "weakness_id": entry.get("weakness_id"),
            "severity": entry.get("severity") or "unknown",
            "priority": entry.get("priority"),
            "confidence": entry.get("confidence"),
            "validation_state": entry.get("validation_state"),
            "location": entry.get("locator") or None,
            "remediation": entry.get("suggested_resolution"),
            "evidence": entry.get("evidence") or [],
        }
        for entry in stored.get("findings") or []
    ]
    findings.sort(key=lambda finding: _SEVERITY_ORDER.get(finding["severity"], len(_SEVERITIES)))
    return {
        "format": EXPORT_FORMAT,
        # Two digests, always, because they answer different questions. ``report_digest`` is the stored row's, the one
        # the integrity check in load_report verified. ``report_projection_digest`` is the served body's, which is what a
        # consumer holding this document can actually check. They are equal unless a legacy snippet was withheld.
        "report_digest": digest,
        "report_projection_digest": public_digest,
        "scan": {
            "id": stored.get("scan_id"),
            "run_id": stored.get("run_id"),
            "status": stored.get("status"),
            "generated_at": stored.get("generated_at"),
            "partial": stored.get("partial"),
            "project": stored.get("project"),
            "asset": stored.get("asset"),
            "artifact_version_id": stored.get("artifact_version_id"),
            "snapshot_digest": stored.get("snapshot_digest"),
        },
        "summary": {
            "total_findings": len(findings),
            "by_severity": dict(Counter(finding["severity"] for finding in findings)),
            "by_validation_state": dict(Counter(finding["validation_state"] or "unknown" for finding in findings)),
            "checks_by_state": (stored.get("coverage") or {}).get("counts") or {},
        },
        "findings": findings,
        "limitations": stored.get("limitations") or [],
        "report": stored,
    }
