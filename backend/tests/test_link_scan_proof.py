"""A link created through the API reaches the publisher and becomes a coverage row (P6.2).

The point of this test is the join, not the units either side of it. The link is created through
``POST /v1/projects/{project_id}/artifact-links`` - never inserted by the test - and the run's scope is the one the scan
endpoint actually created, so the membership the publisher reads is the membership the product wrote. What the publisher
does with it is then the real read and the real write from ``engine/stages/publish.py``.

A verified link produces nothing: a gate that stays quiet on the good case is half a gate.
"""

from __future__ import annotations

import uuid

from sqlalchemy import text
from tests.test_api_flow import env, setup_project, zip_bytes  # noqa: F401  the API world

from tracex.engine.stages import publish
from tracex.modules.reviews import coverage

CONTRACT = b'{"openapi": "3.1.0", "info": {"title": "acme", "version": "1"}, "paths": {}}'


def _contract_version(cl, h, pid: str, identifier: str) -> tuple[str, str]:  # noqa: ANN001
    made = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": identifier, "kind": "url"}, headers=h)
    assert made.status_code == 201, made.text
    stored = cl.post(f"/v1/projects/{pid}/assets/{made.json()['id']}/contracts", params={"label": "acme-api"},
                     content=CONTRACT, headers={**h, "Idempotency-Key": f"scan-{uuid.uuid4().hex[:8]}",
                                                "Content-Type": "application/json"})
    assert stored.status_code == 201, stored.text
    return stored.json()["id"], stored.json()["digest"]


def _run_and_scope(eng, review_id: str) -> tuple[str, str]:  # noqa: ANN001
    with eng.connect() as c:
        row = c.execute(text("SELECT rr.id, s.id FROM review_runs rr JOIN run_scopes s ON s.run_id = rr.id "
                             "WHERE rr.review_id = :r"), {"r": review_id}).one()
    return str(row[0]), str(row[1])


def _publish_links(eng, project_id: str, run_id: str, scope_id: str) -> list[dict]:  # noqa: ANN001
    """The stage's own read and write, in the order the stage runs them."""
    with eng.begin() as c:
        links = publish._unverified_links(c, project_id, scope_id)
    records = coverage.compute_coverage({}, [], set(), unverified_links=links)
    rows = publish.link_rows(coverage.coverage_rows({}, [], records))
    with eng.begin() as c:
        publish._write_link_rows(c, project_id, run_id, scope_id, rows)
    return rows


def _stored(eng, run_id: str, scope_id: str) -> list[tuple]:  # noqa: ANN001
    with eng.connect() as c:
        return [tuple(row) for row in c.execute(
            text("SELECT check_id, state, reason, eligible_count, reviewed_count FROM coverage_records "
                 "WHERE run_id=:r AND scope_id=:s"), {"r": run_id, "s": scope_id}).all()]


def test_a_mismatch_created_through_the_route_becomes_one_coverage_row(env) -> None:  # noqa: F811
    eng, _store, login = env
    cl, h = login("link-scan-mismatch")
    pid, _asset, _contract, _digest = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    left, left_digest = _contract_version(cl, h, pid, "https://a.example/openapi.json")
    right, right_digest = _contract_version(cl, h, pid, "https://b.example/openapi.json")

    scan = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": _asset}, headers=h)
    assert scan.status_code == 202, scan.text
    run_id, scope_id = _run_and_scope(eng, scan.json()["scan_id"])

    made = cl.post(f"/v1/projects/{pid}/artifact-links",
                   json={"left_artifact_version_id": left, "right_artifact_version_id": right,
                         "left_digest": "0" * 64, "right_digest": right_digest}, headers=h)
    assert made.status_code == 201, made.text
    assert made.json()["state"] == "mismatch"

    rows = _publish_links(eng, pid, run_id, scope_id)

    assert [row["check_id"] for row in rows] == [f"artifact-link:{left}:{right}"]
    assert _stored(eng, run_id, scope_id) == [
        (f"artifact-link:{left}:{right}", "unverified", "link.digest_mismatch", 0, 0)]


def test_a_verified_link_writes_no_coverage_row_at_all(env) -> None:  # noqa: F811
    eng, _store, login = env
    cl, h = login("link-scan-verified")
    pid, _asset, _contract, _digest = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    left, left_digest = _contract_version(cl, h, pid, "https://a.example/openapi.json")
    right, right_digest = _contract_version(cl, h, pid, "https://b.example/openapi.json")

    scan = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": _asset}, headers=h)
    assert scan.status_code == 202, scan.text
    run_id, scope_id = _run_and_scope(eng, scan.json()["scan_id"])

    made = cl.post(f"/v1/projects/{pid}/artifact-links",
                   json={"left_artifact_version_id": left, "right_artifact_version_id": right,
                         "left_digest": left_digest, "right_digest": right_digest}, headers=h)
    assert made.status_code == 201, made.text
    assert made.json()["state"] == "verified"

    assert _publish_links(eng, pid, run_id, scope_id) == []
    assert _stored(eng, run_id, scope_id) == []
