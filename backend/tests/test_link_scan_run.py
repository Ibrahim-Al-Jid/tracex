"""A link stored by the route reaches a real run's coverage, written by the pipeline (P6.2).

The link arrives through ``POST /v1/projects/{project_id}/artifact-links``. The scan's own claimed job is then run
through ``process_job`` - the worker's path, the whole pipeline - and what that run published is read back. Nothing
here calls the publish stage's functions or builds a ``Publication``: the run builds it, at ``engine/run.py``, from the
stages that precede publication.

The run's state depends on the environment: with no analyzer binaries installed a check that should have run did not,
so the run ends ``partial`` rather than ``completed``. The row this test is about is written either way - publication
happens before the terminal state is decided - so the test asserts the row and the report body, not a complete review.
"One row" below always means one row for this link; a run writes coverage rows for its checks too.
"""

from __future__ import annotations

import uuid

from sqlalchemy import text
from tests.conftest import NOW, run_attempt  # noqa: F401  the attempt every end-to-end test builds
from tests.test_api_flow import env, setup_project, zip_bytes  # noqa: F401  the API world

from tracex.engine.run import process_job
from tracex.infrastructure.jobs import leases

CONTRACT = b'{"openapi": "3.1.0", "info": {"title": "acme", "version": "1"}, "paths": {}}'


def _contract_version(cl, h, pid: str, identifier: str) -> tuple[str, str]:  # noqa: ANN001
    made = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": identifier, "kind": "url"}, headers=h)
    assert made.status_code == 201, made.text
    stored = cl.post(f"/v1/projects/{pid}/assets/{made.json()['id']}/contracts", params={"label": "acme-api"},
                     content=CONTRACT, headers={**h, "Idempotency-Key": f"scan-{uuid.uuid4().hex[:8]}",
                                                "Content-Type": "application/json"})
    assert stored.status_code == 201, stored.text
    return stored.json()["id"], stored.json()["digest"]


def _link(cl, h, pid: str, left: str, left_digest: str, right: str, right_digest: str):  # noqa: ANN001, ANN202
    return cl.post(f"/v1/projects/{pid}/artifact-links",
                   json={"left_artifact_version_id": left, "right_artifact_version_id": right,
                         "left_digest": left_digest, "right_digest": right_digest}, headers=h)


def _scan_and_run(cl, h, eng, store, pid: str, asset_id: str) -> tuple[str, str, str]:  # noqa: ANN001
    """A scan through the route, its job claimed, and the whole pipeline run over it."""
    scan = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": asset_id}, headers=h)
    assert scan.status_code == 202, scan.text
    with eng.begin() as c:
        job = leases.claim_next(c, "w1", NOW, 60)
    assert job is not None, "the scan route queued no job for the worker to claim"
    state = process_job(run_attempt(eng, job, store))
    with eng.connect() as c:
        scope = str(c.execute(text("SELECT id FROM run_scopes WHERE run_id=:r"), {"r": job.run_id}).scalar_one())
    return str(job.run_id), scope, state


def _members(eng, scope: str) -> set[str]:  # noqa: ANN001
    with eng.connect() as c:
        return {str(v) for v in c.execute(text("SELECT artifact_version_id FROM scope_artifacts WHERE scope_id=:s"),
                                          {"s": scope}).scalars()}


def _link_rows(eng, run_id: str, scope: str) -> list[tuple]:  # noqa: ANN001
    with eng.connect() as c:
        return [tuple(row) for row in c.execute(
            text("SELECT check_id, state, reason, eligible_count, reviewed_count FROM coverage_records "
                 "WHERE run_id=:r AND scope_id=:s AND check_id LIKE 'artifact-link:%' ORDER BY check_id"),
            {"r": run_id, "s": scope}).all()]


def _report(eng, run_id: str) -> str:  # noqa: ANN001
    with eng.connect() as c:
        return str(c.execute(text("SELECT payload_ref FROM reports WHERE run_id=:r"), {"r": run_id}).scalar_one())


def test_a_run_writes_one_coverage_row_for_a_mismatch_stored_by_the_route(env) -> None:  # noqa: F811
    eng, store, login = env
    cl, h = login("link-run-mismatch")
    pid, asset, _contract, _digest = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    left, _left_digest = _contract_version(cl, h, pid, "https://a.example/openapi.json")
    right, right_digest = _contract_version(cl, h, pid, "https://b.example/openapi.json")

    made = _link(cl, h, pid, left, "0" * 64, right, right_digest)
    assert made.status_code == 201, made.text
    assert made.json()["state"] == "mismatch"

    run_id, scope, state = _scan_and_run(cl, h, eng, store, pid, asset)
    # A run that reached publication, whether or not the analyzers were installed: a failed run publishes nothing.
    assert state in {"completed", "partial"}, state

    # The read the publisher takes is scope membership, so the scope is what this asserts before the row.
    assert {left, right} <= _members(eng, scope)
    assert _link_rows(eng, run_id, scope) == [
        (f"artifact-link:{left}:{right}", "unverified", "link.digest_mismatch", 0, 0)]
    assert f"artifact-link:{left}:{right}" in _report(eng, run_id)


def test_a_run_writes_no_coverage_row_for_a_verified_link(env) -> None:  # noqa: F811
    eng, store, login = env
    cl, h = login("link-run-verified")
    pid, asset, _contract, _digest = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    left, left_digest = _contract_version(cl, h, pid, "https://a.example/openapi.json")
    right, right_digest = _contract_version(cl, h, pid, "https://b.example/openapi.json")

    made = _link(cl, h, pid, left, left_digest, right, right_digest)
    assert made.status_code == 201, made.text
    assert made.json()["state"] == "verified"

    run_id, scope, _state = _scan_and_run(cl, h, eng, store, pid, asset)

    assert {left, right} <= _members(eng, scope)
    assert _link_rows(eng, run_id, scope) == []
    assert f"artifact-link:{left}:{right}" not in _report(eng, run_id)
