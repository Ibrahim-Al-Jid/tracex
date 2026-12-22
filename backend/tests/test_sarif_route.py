"""S1.2: the SARIF route, from the stored report, with the access answer proved rather than asserted."""
from __future__ import annotations

import hashlib
import json

from sqlalchemy import text
from tests.test_api_flow import env, fixture_zip  # noqa: F401
from tests.test_status_contract import _scan, _work

from tracex.engine.run import process_job  # noqa: F401


def _published(env, key):  # noqa: F811
    eng, store, a, ha, pid, sid = _scan(env, fixture_zip("positive"), key)
    aid = a.get(f"/v1/projects/{pid}/assets", headers=ha).json()
    aid = (aid["items"] if isinstance(aid, dict) else aid)[0]["id"]
    job, run = _work(eng, store)
    # This container cannot run the sandboxed analyzers, so the run comes out partial; a partial run still publishes
    # the report this test is about. The route is what is under test here, not the tool sandbox.
    assert run() in ("completed", "partial")
    return eng, a, ha, pid, sid, aid


def test_the_owner_gets_the_sarif_and_the_export_is_recorded(env):  # noqa: F811
    eng, a, ha, pid, sid, _aid = _published(env, "key-sarif-route-owner")
    r = a.get(f"/v1/projects/{pid}/scans/{sid}/report.sarif", headers=ha)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/sarif+json")
    assert r.headers["content-disposition"].startswith('attachment; filename="tracex-')
    assert r.headers["content-disposition"].endswith('.sarif"')
    document = json.loads(r.content)
    assert document["version"] == "2.1.0" and len(document["runs"]) == 1
    exported = a.get(f"/v1/projects/{pid}/scans/{sid}/export", headers=ha).json()
    assert len(document["runs"][0]["results"]) == exported["summary"]["total_findings"]
    with eng.connect() as c:
        row = c.execute(text("SELECT format, digest FROM exports WHERE format='sarif'")).one()
    assert row.digest == hashlib.sha256(r.content).hexdigest(), "the recorded digest is the bytes served"


def test_a_non_owner_gets_the_same_404_whether_or_not_a_report_exists(env):  # noqa: F811
    """The point: a 404 that changes when a report is there tells an unauthorised caller that it is there."""
    eng, a, ha, pid, sid, aid = _published(env, "key-sarif-route-with-report")
    # A second scan in the same project that is created and queued but never run, so it has no report. The property
    # under test does not depend on why a report is missing: a non-owner must not be able to tell one state from the
    # other, whether the scan has not run yet or has run and produced nothing.
    sid_no = a.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid},
                    headers={**ha, "Idempotency-Key": "key-sarif-route-no-report"}).json()["scan_id"]
    stranger, hs = env[2]("b")
    with_report = stranger.get(f"/v1/projects/{pid}/scans/{sid}/report.sarif", headers=hs)
    without = stranger.get(f"/v1/projects/{pid}/scans/{sid_no}/report.sarif", headers=hs)
    assert (with_report.status_code, without.status_code) == (404, 404)
    # The request id is per request by design - the envelope carries X-Request-Id so a failure can be traced - so the
    # comparison is the answer without it. Everything else must be identical: a body that differs when a report exists
    # would tell an unauthorised caller that it does.
    def answer(r):
        body = dict(r.json())
        body.pop("request_id", None)
        return body
    assert answer(with_report) == answer(without), "the answer must not depend on whether a report exists"
    assert with_report.headers["content-type"] == without.headers["content-type"]


def test_the_owner_asking_for_a_scan_with_no_report_gets_the_report_code_not_a_404(env):  # noqa: F811
    eng, a, ha, pid, sid, aid = _published(env, "key-sarif-route-owner-noreport")
    sid_no = a.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid},
                    headers={**ha, "Idempotency-Key": "key-sarif-route-owner-nr"}).json()["scan_id"]
    r = a.get(f"/v1/projects/{pid}/scans/{sid_no}/report.sarif", headers=ha)
    assert r.status_code == 409 and r.json()["code"] == "report_not_ready"


def test_a_cancelled_scan_answers_with_no_report(env):  # noqa: F811
    eng, a, ha, pid, sid, aid = _published(env, "key-sarif-route-cancelled")
    sid_no = a.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid},
                    headers={**ha, "Idempotency-Key": "key-sarif-route-cancelled-nr"}).json()["scan_id"]
    cancelled = a.post(f"/v1/projects/{pid}/scans/{sid_no}/cancel",
                       headers={**ha, "Idempotency-Key": "key-sarif-route-cancel"})
    assert cancelled.status_code == 202, cancelled.text
    r = a.get(f"/v1/projects/{pid}/scans/{sid_no}/report.sarif", headers=ha)
    assert r.status_code == 409 and r.json()["code"] == "no_report"
