"""ERR-22: the report route serves the bytes that were stored, and says which digest they are.

`load_report` verifies the stored body against `projection_digest`, and the route used to parse that body and hand it to
a response class that serialised it again: the bytes a client received were a second serialisation, so a client could not
recompute the digest, and a report holding non-ASCII text could not come out byte-identical at all. The route now returns
the stored bytes unchanged with the digest of what it served, and says so when a legacy snippet forced a rebuild.
"""

from __future__ import annotations

import hashlib

from sqlalchemy import text
from tests.helpers import seed_report
from tests.test_api_flow import env, setup_project, zip_bytes  # noqa: F401  (fixtures used as arguments)

DIGEST = "TraceX-Report-Digest"
REGENERATED = "TraceX-Report-Regenerated"


def published(flow, key, payload):  # noqa: ANN001, ANN201
    """A completed scan with one stored report, seeded the way the publish step stores it."""
    eng, _store, login = flow
    client, headers = login(key)
    project_id, asset_id, _, _ = setup_project(client, headers, zip_bytes({"a.js": b"1"}))
    created = client.post(f"/v1/projects/{project_id}/scans", json={"asset_id": asset_id}, headers=headers)
    scan_id = created.json()["scan_id"]
    with eng.begin() as c:
        run = c.execute(text("SELECT id FROM review_runs WHERE review_id=:s"), {"s": scan_id}).scalar_one()
        c.execute(text("UPDATE review_runs SET state='completed', ended_at=now() WHERE id=:r"), {"r": run})
        digest = seed_report(c, project_id, run, payload)
    return client, headers, project_id, scan_id, digest


def test_the_route_serves_the_stored_bytes_and_the_digest_of_those_bytes(env):  # noqa: ANN001, F811
    # A current body, so nothing is projected into the served copy: this test is about the bytes, and the note an older
    # body earns is the subject of the next one.
    payload = {"schema_version": "report-4", "scan_id": "s", "summary": "caf\u00e9: a report with an accent",
               "findings": [], "declared": {"inputs": []}, "observed": {"scope_ids": [], "finding_count": 0,
                                                                        "note": "Every finding was observed."}}
    client, headers, project_id, scan_id, digest = published(env, "bytes", payload)
    response = client.get(f"/v1/projects/{project_id}/scans/{scan_id}/report", headers=headers)
    assert response.status_code == 200, response.text
    assert response.headers[DIGEST] == f"sha-256:{digest}"
    assert hashlib.sha256(response.content).hexdigest() == digest
    # The stored body escapes non-ASCII text; a parsed and re-serialised answer would carry the characters themselves.
    assert b"\\u00e9" in response.content
    assert REGENERATED not in response.headers


def test_a_body_published_before_the_sections_says_that_it_predates_them(env):  # noqa: ANN001, F811
    """ADR-044: the difference between the stored row and the served body is disclosed, never silent."""
    payload = {"schema_version": "report-3", "scan_id": "s", "summary": "an older body", "findings": []}
    client, headers, project_id, scan_id, stored = published(env, "predates", payload)
    response = client.get(f"/v1/projects/{project_id}/scans/{scan_id}/report", headers=headers)
    assert response.status_code == 200, response.text
    served = hashlib.sha256(response.content).hexdigest()
    assert response.headers[DIGEST] == f"sha-256:{served}" and served != stored
    assert response.headers[REGENERATED] == "true"
    assert "predates the declared and observed sections" in response.text


def test_a_rebuilt_legacy_report_is_disclosed_and_its_digest_describes_what_was_served(env):  # noqa: ANN001, F811
    payload = {"schema_version": "report-1", "scan_id": "s",
               "findings": [{"id": "f1", "snippet": {"text": "unverified code"}}]}
    client, headers, project_id, scan_id, stored = published(env, "legacy", payload)
    response = client.get(f"/v1/projects/{project_id}/scans/{scan_id}/report", headers=headers)
    assert response.status_code == 200, response.text
    assert response.headers[REGENERATED] == "true"
    served = hashlib.sha256(response.content).hexdigest()
    assert response.headers[DIGEST] == f"sha-256:{served}" and served != stored
    assert "redaction cannot be verified" in response.text
