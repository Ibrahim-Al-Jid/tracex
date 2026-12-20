"""A download is recorded, in the format that was downloaded, with the digest of the bytes that were served.

`exports` was declared for this and never written, and its constraint allowed only json while the PDF route has been
serving a second format. A user could not answer "what did we send the customer, and which report was it built from".

The digest is the point of the row, so the tests read it against the bytes the client received and not against a form
the module happens to produce: a recorded digest of some other encoding is a file nobody can match (ERR-15).
"""

from __future__ import annotations

import hashlib
import json

import pytest
from sqlalchemy import text

from helpers import make_world, seed_report
from test_api_flow import env as flow_env  # noqa: F401  (the fixture is used by name)
from test_api_flow import zip_bytes
from test_report_contract import _body as report_body
from test_status_contract import _scan
from tracex.infrastructure.storage.objects import LocalObjectStore, ObjectStoreError, ObjectUnavailable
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
    # What the route sends is what the module returns, so these are the served bytes and not a second encoding of them.
    assert row.digest == hashlib.sha256(document.content).hexdigest()
    assert json.loads(document.content)["format"] == report.EXPORT_FORMAT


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


def _published(flow, key: str):  # type: ignore[no-untyped-def]
    """A scan whose run completed with a stored report: what both downloads read."""
    eng, _store, client, headers, project_id, scan_id = _scan(flow, zip_bytes({"a.js": b"x=1"}), key)
    with eng.begin() as c:
        run = c.execute(text("SELECT id FROM review_runs LIMIT 1")).scalar_one()
        c.execute(text("UPDATE review_runs SET state='completed', ended_at=now() WHERE id=:r"), {"r": run})
        seed_report(c, project_id, run, report_body())
    return eng, client, headers, project_id, scan_id


def test_the_route_serves_the_bytes_the_row_records_a_digest_for(flow_env) -> None:  # noqa: F811  # type: ignore[no-untyped-def]
    """The one defect: a row proving a download must prove the bytes the client actually got."""
    eng, client, headers, project_id, scan_id = _published(flow_env, "key-export-digest")
    answer = client.get(f"/v1/projects/{project_id}/scans/{scan_id}/export", headers=headers)
    assert answer.status_code == 200, answer.text
    with eng.begin() as c:
        digest = c.execute(text("SELECT digest FROM exports WHERE project_id=:p AND format='json'"),
                           {"p": project_id}).scalar_one()
    assert digest == hashlib.sha256(answer.content).hexdigest()
    # And the bytes are one serialisation, so a client holding the file can recompute the digest from what it has
    # instead of having to know which encoder wrote it.
    assert answer.content == report.json_bytes(answer.json())


def _stored_pdf(engine, world, store, monkeypatch):  # type: ignore[no-untyped-def]
    """One PDF drawn and cached, with the renderer counted so a second call can say whether it drew again."""
    from tracex.infrastructure.render import pdf as report_pdf

    drawn: list[int] = []
    real = report_pdf.render_body
    monkeypatch.setattr(report_pdf, "render_body", lambda body: drawn.append(1) or real(body))
    first = _export(engine, world, pdf=True, store=store)
    return first, drawn


def test_the_cached_pdf_is_served_only_when_it_is_the_bytes_the_row_recorded(engine, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """ERR-18, interim: a verified cache read, until the shared verified storage read exists."""
    world = _world(engine)
    store = LocalObjectStore(tmp_path / "obj")
    first, drawn = _stored_pdf(engine, world, store, monkeypatch)
    second = _export(engine, world, pdf=True, store=store)
    assert second.content == first.content
    assert len(drawn) == 1  # served from the store, not drawn again


def test_a_cached_pdf_that_no_longer_matches_its_digest_is_drawn_again(engine, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    world = _world(engine)
    store = LocalObjectStore(tmp_path / "obj")
    first, drawn = _stored_pdf(engine, world, store, monkeypatch)
    with engine.begin() as c:
        ref = c.execute(text("SELECT object_ref FROM exports WHERE project_id=:p AND format='pdf'"),
                        {"p": world["project_id"]}).scalar_one()
        key, _, version = ref.partition("@")
        path = store.root / key / version
        path.chmod(0o600)
        path.write_bytes(first.content + b"tampered")  # the bytes on disk are no longer the recorded ones
    second = _export(engine, world, pdf=True, store=store)
    assert second.content == first.content
    assert len(drawn) == 2  # it was drawn again rather than served as verified


def test_a_cached_pdf_with_no_recorded_digest_is_drawn_again(engine, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    world = _world(engine)
    store = LocalObjectStore(tmp_path / "obj")
    first, drawn = _stored_pdf(engine, world, store, monkeypatch)
    with engine.begin() as c:
        c.execute(text("UPDATE exports SET digest='' WHERE project_id=:p AND format='pdf'"), {"p": world["project_id"]})
    second = _export(engine, world, pdf=True, store=store)
    assert second.content == first.content
    assert len(drawn) == 2


class _ReadsFail:
    """The same store, with reads failing the way one of the two failures the interim check separates does."""

    def __init__(self, inner, failure: Exception) -> None:  # type: ignore[no-untyped-def]
        self._inner, self._failure = inner, failure

    def get(self, key: str, version: str) -> bytes:
        raise self._failure

    def put(self, key: str, data: bytes):  # type: ignore[no-untyped-def]
        return self._inner.put(key, data)


def test_a_store_that_cannot_be_reached_is_an_answer_of_its_own(engine, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """ERR-18, interim: an unreachable store is retryable and says nothing about the report.

    It must not become "draw it again": the report is fine, a retry may well serve the stored bytes, and drawing a
    second copy would answer a question nobody asked.
    """
    world = _world(engine)
    store = LocalObjectStore(tmp_path / "obj")
    _, drawn = _stored_pdf(engine, world, store, monkeypatch)
    unreachable = _ReadsFail(store, ObjectUnavailable("the store could not be reached"))
    with pytest.raises(ObjectUnavailable):
        _export(engine, world, pdf=True, store=unreachable)
    assert len(drawn) == 1  # nothing was drawn again


def test_a_cached_pdf_whose_object_is_gone_is_drawn_again(engine, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """The other failure: the object is not there, so the report is drawn and stored again rather than failing."""
    world = _world(engine)
    store = LocalObjectStore(tmp_path / "obj")
    first, drawn = _stored_pdf(engine, world, store, monkeypatch)
    missing = _ReadsFail(store, ObjectStoreError("no such object"))
    second = _export(engine, world, pdf=True, store=missing)
    assert second.content == first.content
    assert len(drawn) == 2  # drawn again, because there was nothing to serve
