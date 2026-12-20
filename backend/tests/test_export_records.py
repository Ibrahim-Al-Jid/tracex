"""A download is recorded, in the format that was downloaded.

`exports` was declared for this and never written, and its constraint allowed only json while the PDF route has been
serving a second format. A user could not answer "what did we send the customer, and which report was it built from".
"""

from __future__ import annotations

import hashlib
import json

from sqlalchemy import text

from helpers import make_world, seed_report
from tracex.infrastructure.storage.objects import LocalObjectStore
from tracex.modules.reviews import report

PAYLOAD = {"schema_version": "report-3", "run_id": "r", "scan_id": "s", "status": "completed",
           "generated_at": "2026-01-01T00:00:00Z", "snapshot_digest": "a" * 64, "scopes": [], "partial": False,
           "exclusions": [], "comparison": {}, "code_index": {}, "limitations": [],
           "coverage": {"counts": {"executed": 0, "skipped": 0}, "records": []},
           "not_applicable": [], "findings": []}


def _world(engine):  # type: ignore[no-untyped-def]
    world = make_world(engine, with_artifact_version=True)
    with engine.begin() as c:
        seed_report(c, world["project_id"], world["run_id"], PAYLOAD)
    return world


def _rows(engine, world):  # type: ignore[no-untyped-def]
    with engine.begin() as c:
        return c.execute(text("SELECT format, digest, object_ref, actor_id FROM exports WHERE project_id=:p"),
                         {"p": world["project_id"]}).all()


def _export(engine, world, *, pdf: bool, store=None):  # type: ignore[no-untyped-def]
    with engine.begin() as c:
        if pdf:
            return report.pdf(c, project_id=world["project_id"], run_id=world["run_id"], public_state="completed",
                              review_id=world["review_id"], actor_id=world["account_id"],
                              audit_denied=lambda *a, **k: None, store=store)
        return report.export(c, project_id=world["project_id"], run_id=world["run_id"], public_state="completed",
                             review_id=world["review_id"], actor_id=world["account_id"],
                             audit_denied=lambda *a, **k: None)


def test_a_json_export_is_recorded_with_the_digest_of_the_bytes_sent(engine) -> None:  # type: ignore[no-untyped-def]
    world = _world(engine)
    document = _export(engine, world, pdf=False)
    (row,) = _rows(engine, world)
    assert row.format == "json"
    assert row.actor_id == world["account_id"]
    assert row.object_ref.startswith("inline:")
    # The digest is of the bytes the client receives, not of a second serialisation of the same document: the route
    # serves `content` unchanged, so hashing it is hashing the download.
    assert row.digest == hashlib.sha256(document.content).hexdigest()
    assert document.content.startswith(b"{\n  \"") and document.content.endswith(b"}\n")
    assert json.loads(document.content)["schema_version"] == PAYLOAD["schema_version"]


def test_a_pdf_export_is_recorded_in_its_own_format(engine, tmp_path) -> None:  # type: ignore[no-untyped-def]
    world = _world(engine)
    document = _export(engine, world, pdf=True, store=LocalObjectStore(tmp_path / "obj"))
    (row,) = _rows(engine, world)
    assert row.format == "pdf"
    assert row.digest == hashlib.sha256(document.content).hexdigest()


def test_a_second_download_of_one_format_keeps_one_row(engine) -> None:  # type: ignore[no-untyped-def]
    world = _world(engine)
    _export(engine, world, pdf=False)
    _export(engine, world, pdf=False)
    assert len(_rows(engine, world)) == 1


def test_the_pdf_is_drawn_once_and_served_from_the_store_after(engine, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Two downloads of one report are the same file, drawn once."""
    from tracex.infrastructure.render import pdf as report_pdf

    world = _world(engine)
    store = LocalObjectStore(tmp_path / "obj")
    drawn = []
    real = report_pdf.render_body
    monkeypatch.setattr(report_pdf, "render_body", lambda body: drawn.append(1) or real(body))
    first = _export(engine, world, pdf=True, store=store)
    second = _export(engine, world, pdf=True, store=store)
    assert len(drawn) == 1
    assert first.content == second.content
    (row,) = _rows(engine, world)
    assert row.object_ref.startswith("projects/")
    assert "@" in row.object_ref
