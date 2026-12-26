"""A6: run and stage states, safe messages, coverage, and the export built only from the stored report."""
from __future__ import annotations

import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import create_engine, event, text
from tests.conftest import TOOL_ROOT
from tests.helpers import seed_report
from tests.test_api_flow import env, fixture_zip, setup_project, zip_bytes  # noqa: F401
from tests.test_foundation_units import NOW

from tracex.core.limits import load_limits
from tracex.deterministic.catalog import load_registry
from tracex.deterministic.dispatch.failure import ToolFailure
from tracex.deterministic.plan import plan_scan, tools_to_run
from tracex.engine.run import Attempt, process_job
from tracex.engine.stages import static as static_stage
from tracex.infrastructure.jobs import leases
from tracex.modules.ingestion.snapshot import extract_zip
from tracex.modules.reviews import report as report_module
from tracex.modules.reviews import status as pub
from tracex.modules.reviews.report import build_export, json_bytes

SEMGREP = pytest.mark.skipif(not (TOOL_ROOT / "bin" / "semgrep").exists(), reason="needs semgrep at /tmp/sg")
SECRET_TEXT = "boom /etc/shadow TOKEN-123 Traceback"


def _scan(env, data, key):  # noqa: F811
    eng, store, login = env
    a, ha = login("a")
    pid, aid, _, _ = setup_project(a, ha, data)
    sid = a.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers={**ha, "Idempotency-Key": key}).json()["scan_id"]
    return eng, store, a, ha, pid, sid


def _work(eng, store):
    with eng.begin() as c:
        job = leases.claim_next(c, "w1", NOW, 60)
    return job, lambda: process_job(Attempt(
                                        engine=eng,
                                        job=job,
                                        store=store,
                                        reg=load_registry(),
                                        limits=load_limits(),
                                        tool_root=TOOL_ROOT,
                                        now=NOW,
                                    ))


def _status(a, pid, sid):
    r = a.get(f"/v1/projects/{pid}/scans/{sid}/status")
    assert r.status_code == 200
    return r.json()


def _consistent(a, pid, sid, state):
    """The scan, the list, the status and the findings page all say the same state."""
    st = _status(a, pid, sid)
    assert st["state"] == state
    assert [i["state"] for i in a.get(f"/v1/projects/{pid}/scans").json()["items"]] == [state]
    assert a.get(f"/v1/projects/{pid}/scans/{sid}/findings").json()["scan_state"] == state
    return st


def test_public_state_vocabulary_hides_internal_states():
    assert {pub.public_run_state(s) for s in ("preparing", "running", "validating", "publishing")} == {"running"}
    assert pub.public_run_state("something_new") == "failed"
    assert set(pub.PUBLIC_RUN_STATES) == {pub.public_run_state(s) for s in (
        "queued", "running", "completed", "partial", "failed", "cancelled")}
    assert pub.reason_code("anything with /etc/passwd") == "internal_error"
    assert pub.reason_message("nope") == pub.REASON_MESSAGES["internal_error"]


def test_queued_scan_shows_every_stage_queued(env):  # noqa: F811
    eng, store, a, ha, pid, sid = _scan(env, zip_bytes({"a.js": b"x=1"}), "key-st-0001")
    st = _consistent(a, pid, sid, "queued")
    assert [s["stage"] for s in st["stages"]] == ["ingest", "static_analysis", "specialist_analysis", "validation", "report"]
    assert {s["state"] for s in st["stages"]} == {"queued"}
    assert st["coverage"] is None and st["report_available"] is False and st["failure"] is None
    r = a.get(f"/v1/projects/{pid}/scans/{sid}/report")
    assert r.status_code == 409 and r.json()["code"] == "report_not_ready"
    assert a.get(f"/v1/projects/{pid}/scans/{sid}/export").json()["code"] == "report_not_ready"


def test_cancel_marks_every_open_stage_cancelled(env):  # noqa: F811
    eng, store, a, ha, pid, sid = _scan(env, zip_bytes({"a.js": b"x=1"}), "key-st-0002")
    assert a.post(f"/v1/projects/{pid}/scans/{sid}/cancel", headers=ha).status_code == 202
    st = _consistent(a, pid, sid, "cancelled")
    assert {s["state"] for s in st["stages"]} == {"cancelled"} and st["failure"] is None
    assert all(s["message"] for s in st["stages"])
    r = a.get(f"/v1/projects/{pid}/scans/{sid}/report")
    assert r.status_code == 409 and r.json()["code"] == "no_report"


def test_worker_sees_a_cancel_and_leaves_no_stage_open(env):  # noqa: F811
    eng, store, a, ha, pid, sid = _scan(env, zip_bytes({"a.js": b"x=1"}), "key-st-0003")
    job, run = _work(eng, store)
    with eng.begin() as c:  # cancelled after the claim, before the worker started
        c.execute(text("UPDATE review_runs SET state='cancelled', ended_at=:n WHERE id=:r"), {"n": NOW, "r": job.run_id})
    assert run() == "cancelled"
    assert {s["state"] for s in _status(a, pid, sid)["stages"]} == {"cancelled"}


def test_failure_has_a_safe_message_and_marks_later_stages(env, monkeypatch):  # noqa: F811
    eng, store, a, ha, pid, sid = _scan(env, zip_bytes({"a.js": b"x=1"}), "key-st-0004")
    job, run = _work(eng, store)
    monkeypatch.setattr(store, "get", lambda *_: (_ for _ in ()).throw(RuntimeError(SECRET_TEXT)))
    assert run() == "failed:internal_error"
    st = _consistent(a, pid, sid, "failed")
    states = {s["stage"]: s for s in st["stages"]}
    assert states["ingest"]["state"] == "failed" and states["ingest"]["reason_code"] == "internal_error"
    assert states["static_analysis"]["state"] == "skipped" and states["static_analysis"]["reason_code"] == "upstream_failed"
    assert states["report"]["state"] == "skipped"
    assert states["specialist_analysis"]["state"] == states["validation"]["state"] == "skipped"
    assert st["failure"] == {"stage": "ingest", "code": "internal_error", "message": pub.REASON_MESSAGES["internal_error"]}
    # The single-scan route is gone and its three fields were a subset of this one, so the status body is the whole of
    # what a client can read about the run here.
    blob = a.get(f"/v1/projects/{pid}/scans/{sid}/status").text
    assert "shadow" not in blob and "TOKEN-123" not in blob and "RuntimeError" not in blob and "Traceback" not in blob
    with eng.connect() as c:  # the raw text is not stored in the stage row either
        assert "shadow" not in str(c.execute(text("SELECT reason FROM stage_runs")).all())
    assert a.get(f"/v1/projects/{pid}/scans/{sid}/report").json()["code"] == "no_report"


def test_tool_failure_status_maps_to_a_public_reason(env, monkeypatch, tmp_path):  # noqa: F811
    """A tool that fails is failed coverage on the checks it served, not a failed review.

    The review still publishes what the tools that did finish found, and the stage says so in public words: the
    static stage completes with the static_checks_failed reason, the run is partial, and the report stays available.
    """
    eng, store, a, ha, pid, sid = _scan(env, fixture_zip("positive"), "key-st-0005")
    job, run = _work(eng, store)
    monkeypatch.setattr(static_stage, "run_registered_tool", lambda *a_, **k: (_ for _ in ()).throw(ToolFailure("timeout", SECRET_TEXT)))
    assert run() == "partial"
    st = _status(a, pid, sid)
    states = {s["stage"]: s for s in st["stages"]}
    assert states["ingest"]["state"] == "completed"
    assert states["static_analysis"]["state"] == "completed"
    assert states["static_analysis"]["reason_code"] == "static_checks_failed"
    assert st["partial"] is True and st["failure"] is None
    failed = {r["check_id"]: r for r in st["coverage"]["records"] if r["state"] == "failed"}
    # Every check a tool that timed out was going to run is failed coverage, and nothing else is: a tool that did not
    # finish says nothing about the checks it would have run, and a check it was never going to run says nothing
    # either. Both sides are derived - the tools that read this fixture, and the checks the plan calls applicable for
    # them - never listed: a check added to a tool belongs in this set the moment it exists, and a hand-written set
    # silently stops describing the catalogue. The plan is the run's own notion of "served": a check the plan leaves
    # not_applicable for this tree (a Django check on an Express app) has no verdict to fail.
    reg = load_registry()
    snap = extract_zip(fixture_zip("positive"), tmp_path / "plan", load_limits())
    plan = plan_scan(reg, snap.files, snap.root, set())
    ran = tools_to_run(reg, snap.files)
    served = {cid for cid, cap in reg.capabilities.items()
              if cap.get("tool_id") in ran and plan.capabilities[cid].state == "applicable"}
    assert set(failed) == served
    # The reason names the tool that failed, so a reader knows which one to look at, and it carries nothing the tool
    # said beyond that. This fixture is a JavaScript tree, so the source scanner and the secrets scanner are the tools
    # it gives work to; that is a fact about the fixture, not a list the assertion depends on.
    assert {r["reason"].split(":")[0] for r in failed.values()} == set(ran) == {"semgrep", "gitleaks"}
    assert all(r["reason"].startswith(tuple(f"{tool}: " for tool in ran)) for r in failed.values())
    assert "TOKEN-123" not in str(st)
    assert a.get(f"/v1/projects/{pid}/scans/{sid}/report").status_code == 200


def test_digest_mismatch_is_reported_with_its_own_code(env, monkeypatch):  # noqa: F811
    eng, store, a, ha, pid, sid = _scan(env, zip_bytes({"a.js": b"x=1"}), "key-st-0006")
    job, run = _work(eng, store)
    monkeypatch.setattr(store, "get", lambda *_: b"different bytes")
    assert run() == "failed:artifact_digest_mismatch"
    assert _status(a, pid, sid)["failure"]["code"] == "artifact_digest_mismatch"


@SEMGREP
def test_completed_run_report_coverage_and_export_agree(env):  # noqa: F811
    eng, store, a, ha, pid, sid = _scan(env, fixture_zip("positive"), "key-st-0007")
    job, run = _work(eng, store)
    assert run() == "completed"
    st = _consistent(a, pid, sid, "completed")
    by = {s["stage"]: s for s in st["stages"]}
    assert {n: x["state"] for n, x in by.items() if n != "specialist_analysis"} == {
        n: "completed" for n in ("ingest", "static_analysis", "validation", "report")}
    assert by["specialist_analysis"]["state"] == "skipped" and by["specialist_analysis"]["reason_code"] == "model_not_configured"
    assert st["agents"] == [] and st["report_available"] and st["partial"] is False
    report = a.get(f"/v1/projects/{pid}/scans/{sid}/report").json()
    assert report["schema_version"] == "report-4" and report["status"] == "completed"
    assert st["coverage"] == report["coverage"] and report["coverage"]["records"]
    f = report["findings"][0]
    assert f["evidence"] and f["suggested_resolution"] and f["needs_review"] == (f["validation_state"] == "needs_review")
    items = a.get(f"/v1/projects/{pid}/scans/{sid}/findings").json()["items"]
    assert [x["finding_id"] for x in items] == [x["finding_id"] for x in report["findings"]]
    # The export is the stored report, verbatim, and does not read the findings or coverage tables.
    seen: list[str] = []
    listener = lambda conn, cur, stmt, *_: seen.append(stmt)  # noqa: E731
    event.listen(eng, "before_cursor_execute", listener)
    try:
        exp = a.get(f"/v1/projects/{pid}/scans/{sid}/export")
    finally:
        event.remove(eng, "before_cursor_execute", listener)
    assert exp.status_code == 200 and exp.json()["format"] == "tracex-export-5" and exp.json()["report"] == report
    live = ("finding_occurrences", "coverage_records", "evidence", "findings", "risk_assessments")
    assert not [s for s in seen if any(f" {t} " in s.lower() or f" {t}\n" in s.lower() for t in live)]
    # Changing live rows afterwards does not change the export.
    with eng.begin() as c:
        c.execute(text("UPDATE finding_occurrences SET observation_state='not_observed'"))
    assert a.get(f"/v1/projects/{pid}/scans/{sid}/export").json()["report"] == report


def _publish_rows(eng, pid, sid, coverage_rows_, body_coverage):
    """A run that has published: coverage rows, a stored body, and the completed state the status route reads."""
    with eng.begin() as c:
        run = c.execute(text("SELECT id FROM review_runs WHERE review_id=:r"), {"r": sid}).scalar_one()
        scope = c.execute(text("SELECT id FROM run_scopes WHERE run_id=:r"), {"r": run}).scalar_one()
        for check_id, state, reason, eligible, reviewed in coverage_rows_:
            c.execute(text("INSERT INTO coverage_records(project_id,run_id,scope_id,check_id,target,state,reason,"
                           "eligible_count,reviewed_count) VALUES (:p,:r,:s,:k,'.',:st,:re,:e,:rv)"),
                      {"p": pid, "r": run, "s": scope, "k": check_id, "st": state, "re": reason,
                       "e": eligible, "rv": reviewed})
        seed_report(c, pid, run, {"schema_version": "report-1", "coverage": body_coverage})
        c.execute(text("UPDATE review_runs SET state='completed', ended_at=now() WHERE id=:r"), {"r": run})


def test_status_serves_the_coverage_the_run_wrote_not_a_parse_of_the_body(env):  # noqa: F811
    """Two answers exist for a published run: the rows it wrote and the body it stored. The rows are the cheap one and
    the one status answers with, so the two can never drift in the direction of the body."""
    eng, store, a, ha, pid, sid = _scan(env, zip_bytes({"app.js": b"x = 1\n"}), "key-cov-0001")
    _publish_rows(eng, pid, sid,
                  [("CAP-WK-001-express-session", "executed", None, 2, 2),
                   ("CAP-WK-002-pypi-lockfile", "not_applicable", "no lockfile", 0, 0)],
                  {"counts": {"executed": 9}, "records": []})
    st = _status(a, pid, sid)
    assert st["coverage"]["counts"] == {"executed": 1, "not_applicable": 1}
    assert [r["check_id"] for r in st["coverage"]["records"]] == ["CAP-WK-001-express-session",
                                                                  "CAP-WK-002-pypi-lockfile"]


def test_a_report_published_before_the_rows_were_written_still_answers_with_its_coverage(env):  # noqa: F811
    """History keeps its coverage: a run with no coverage rows has only its body, and the body is what status reads then.
    Dropping it would tell a reader a review covered nothing."""
    eng, store, a, ha, pid, sid = _scan(env, zip_bytes({"app.js": b"x = 1\n"}), "key-cov-0002")
    _publish_rows(eng, pid, sid, [],
                  {"counts": {"executed": 3},
                   "records": [{"check_id": "CAP-OLD", "state": "executed", "reason": None,
                                "eligible_count": 3, "reviewed_count": 3}]})
    st = _status(a, pid, sid)
    assert st["coverage"]["counts"] == {"executed": 3}
    assert [record["check_id"] for record in st["coverage"]["records"]] == ["CAP-OLD"]


@SEMGREP
def test_clean_run_skips_static_analysis_with_a_reason_or_completes(env):  # noqa: F811
    eng, store, a, ha, pid, sid = _scan(env, zip_bytes({"README.md": b"# nothing to analyse\n"}), "key-st-0008")
    job, run = _work(eng, store)
    assert run() in ("completed", "partial")
    st = _status(a, pid, sid)
    sa = {s["stage"]: s for s in st["stages"]}["static_analysis"]
    # The point is that a run over a tree with nothing to analyse never reports a stage that did nothing without
    # saying so. A documentation-only tree still has files, and the secrets checks read every file in the snapshot,
    # so the stage runs; what the report has to carry is the checks that had nothing to read. A snapshot with no
    # files at all is the case that skips, and it says `no_applicable_files` when it does.
    if sa["state"] == "skipped":
        assert sa["reason_code"] == "no_applicable_files" and sa["message"]
    else:
        assert sa["state"] == "completed", sa
    assert st["coverage"]["counts"].get("not_applicable")
    assert st["coverage"]["counts"].get("executed")


def test_export_is_a_pure_function_of_the_stored_report():
    source_location = {"path": "src/settings.py", "start_line": 3, "end_line": 5}
    package_location = {"path": "package-lock.json", "package": "example", "version": "1.0", "advisory_id": "TEST-1"}
    evidence = [{"id": "e1", "locator": source_location, "content_digest": "a" * 64}]
    stored = {
        "scan_id": "s1", "status": "partial", "partial": True, "project": {"id": "p1", "name": "مشروع"},
        "findings": [
            {"finding_id": "dep", "weakness_id": "DEP-1", "severity": "medium", "locator": package_location},
            {"finding_id": "src", "weakness_name": "Unsafe setting", "severity": "high", "locator": source_location,
             "validation_state": "needs_review", "evidence": evidence, "suggested_resolution": "Use the safe setting."},
        ],
        "coverage": {"counts": {"executed": 2, "skipped": 1}}, "limitations": ["One check was skipped."],
    }
    document = build_export(json.dumps(stored), "d" * 64)
    assert document["format"] == "tracex-export-5" and document["report_digest"] == "d" * 64
    assert document["report"] == stored
    assert document["scan"]["id"] == "s1" and document["scan"]["partial"] is True
    assert document["summary"] == {"total_findings": 2, "by_severity": {"high": 1, "medium": 1},
                                   "by_validation_state": {"needs_review": 1, "unknown": 1},
                                   "checks_by_state": {"executed": 2, "skipped": 1}}
    first, second = document["findings"]
    assert first["location"] == source_location and first["evidence"] == evidence
    assert first["remediation"] == "Use the safe setting."
    assert second["location"] == package_location and second["title"] == "DEP-1"
    assert document["limitations"] == stored["limitations"]


def test_tampered_report_is_never_served_or_recomputed(env):  # noqa: F811
    eng, store, a, ha, pid, sid = _scan(env, zip_bytes({"a.js": b"x=1"}), "key-st-0009")
    with eng.begin() as c:
        run = c.execute(text("SELECT id FROM review_runs LIMIT 1")).scalar_one()
        c.execute(text("UPDATE review_runs SET state='completed', ended_at=now() WHERE id=:r"), {"r": run})
        seed_report(c, pid, run, {"schema_version": "report-1", "scan_id": sid, "findings": []})
    exported = a.get(f"/v1/projects/{pid}/scans/{sid}/export")
    assert exported.status_code == 200 and exported.headers["content-type"] == "application/json"
    assert exported.headers["content-disposition"].startswith("attachment;")
    # One serialisation, and the row records the digest of exactly the bytes the client received (ERR-15). The exports
    # row holds that digest and a reference to the report it was built from, not a copy of the bytes, so the bytes are
    # compared where they can be seen: against the document the stored report row produces, byte for byte, and against
    # the digest the export row recorded for what was sent.
    with eng.begin() as c:
        recorded = c.execute(text("SELECT digest FROM exports WHERE project_id=:p AND format='json'"),
                             {"p": pid}).scalar_one()
        stored_body, stored_digest = report_module.load_report(
            c, pid, run, "completed", audit_denied=lambda *a, **k: None, actor_id=None, target=str(run))
    assert hashlib.sha256(exported.content).hexdigest() == recorded
    assert exported.content == json_bytes(report_module.build_export(stored_body, stored_digest))
    assert exported.json()["summary"]["total_findings"] == 0
    with eng.begin() as c:
        recorded_export = c.execute(text("SELECT digest, object_ref FROM exports WHERE project_id=:p AND format='json'"),
                                    {"p": pid}).one()
    with eng.begin() as c:
        c.execute(text("ALTER TABLE reports DISABLE TRIGGER USER"))
        c.execute(text("UPDATE reports SET payload_ref='inline:{\"findings\":[1]}'"))
        c.execute(text("ALTER TABLE reports ENABLE TRIGGER USER"))
    with eng.begin() as c:
        tampered_report = c.execute(text("SELECT projection_digest, payload_ref FROM reports "
                                        "WHERE project_id=:p AND run_id=:r"), {"p": pid, "r": run}).one()
    for path in ("report", "export"):
        r = a.get(f"/v1/projects/{pid}/scans/{sid}/{path}")
        assert r.status_code == 500 and r.json()["code"] == "report_integrity" and "findings" not in r.text
    # A refused request records nothing: the row still says what was sent, so a reader can still match the file they
    # hold against it, and the refused attempt cannot have replaced that record with one for a body that failed.
    with eng.begin() as c:
        after = c.execute(text("SELECT digest, object_ref FROM exports WHERE project_id=:p AND format='json'"),
                          {"p": pid}).one()
    assert (after.digest, after.object_ref) == (recorded_export.digest, recorded_export.object_ref)
    # And the report row is left as the tampered body left it: neither the stored body nor the digest it is checked
    # against was rewritten by a request that refused to serve it, so nothing was recomputed and stored in its place.
    with eng.begin() as c:
        after_report = c.execute(text("SELECT projection_digest, payload_ref FROM reports "
                                      "WHERE project_id=:p AND run_id=:r"), {"p": pid, "r": run}).one()
    assert (after_report.projection_digest, after_report.payload_ref) == (tampered_report.projection_digest,
                                                                          tampered_report.payload_ref)
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM audit_events WHERE event_type='report.integrity'")).scalar_one() == 2


def test_partial_state_is_flagged_and_explained(env):  # noqa: F811
    eng, store, a, ha, pid, sid = _scan(env, zip_bytes({"a.js": b"x=1"}), "key-st-0010")
    with eng.begin() as c:
        c.execute(text("UPDATE review_runs SET state='partial', ended_at=now()"))
    st = _consistent(a, pid, sid, "partial")
    assert st["partial"] is True and "did not run" in st["message"]


def test_other_account_cannot_read_status_report_or_export(env):  # noqa: F811
    eng, store, a, ha, pid, sid = _scan(env, zip_bytes({"a.js": b"x=1"}), "key-st-0011")
    b, hb = env[2]("b")
    for path in ("status", "report", "export", ""):
        assert b.get(f"/v1/projects/{pid}/scans/{sid}/{path}".rstrip("/")).status_code == 404


def _run_id(eng, pid):  # type: ignore[no-untyped-def]
    with eng.connect() as c:
        return c.execute(text("SELECT id FROM review_runs WHERE project_id=:p ORDER BY created_at DESC LIMIT 1"),
                         {"p": pid}).scalar_one()


def test_status_does_not_read_a_report_stored_out_of_line(env):  # noqa: F811
    """A non-inline payload_ref must not be sliced as if it were inline, which raised out of the status route."""
    eng, store, a, ha, pid, sid = _scan(env, zip_bytes({"a.js": b"1"}), "key-status-non-inline")
    run = _run_id(eng, pid)
    with eng.begin() as c:
        c.execute(text("INSERT INTO reports(project_id,run_id,schema_version,projection_digest,payload_ref,"
                       "report_date,ordinal) VALUES (:p,:r,1,:d,:ref,current_date,1)"),
                  {"p": pid, "r": run, "d": "0" * 64, "ref": "s3://bucket/report.json"})
    st = _status(a, pid, sid)
    # The row exists, so the report is present; it just cannot be served from here.
    assert st["coverage"] is None and st["report_available"] is True


def test_status_does_not_serve_coverage_from_a_report_that_failed_its_digest(env):  # noqa: F811
    eng, store, a, ha, pid, sid = _scan(env, zip_bytes({"a.js": b"1"}), "key-status-tampered")
    run = _run_id(eng, pid)
    with eng.begin() as c:
        seed_report(c, pid, run, {"schema_version": "report-1", "coverage": {"counts": {"files": 1}}})
        c.execute(text("ALTER TABLE reports DISABLE TRIGGER USER"))
        c.execute(text("UPDATE reports SET payload_ref='inline:{\"coverage\": {\"counts\": {\"files\": 99}, "
                       "\"records\": []}}'"))
        c.execute(text("ALTER TABLE reports ENABLE TRIGGER USER"))
    st = _status(a, pid, sid)
    assert st["coverage"] is None, "status served coverage out of a report that failed its integrity check"
    assert st["report_available"] is True, "the report exists; only its coverage cannot be served"
    r = a.get(f"/v1/projects/{pid}/scans/{sid}/report")
    assert r.status_code == 500 and r.json()["code"] == "report_integrity"


def _a_backend_is_waiting_on_a_lock(eng) -> bool:  # type: ignore[no-untyped-def]
    """Whether any other backend of this database is blocked on a lock, which is the publish stuck on the index."""
    with eng.connect() as c:
        return bool(c.execute(text(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
            "AND wait_event_type = 'Lock' AND pid <> pg_backend_pid()")).scalar_one())


def test_a_publish_that_loses_the_ordinal_race_fails_with_its_own_code(env):  # noqa: F811
    """A 23505 on ``uq_reports_project_date_ordinal`` is its own reason code, not ``internal_error``.

    The ordinal is ``max+1`` under a project row lock, so two publishes that both take that lock cannot collide: the
    second waits, and by the time it reads the highest number the first one's row is committed. The collision is
    reachable only when a publish's snapshot predates another writer's commit, so this test runs the publish on a
    REPEATABLE READ engine - the one thing it changes - and holds a competing row uncommitted in a second transaction.
    The publish reads max=0 from its own snapshot, computes 1, and its INSERT hits the index the moment the holder
    commits. Everything else is production: ``process_job`` and ``_publish`` as they ship, the real constraint, and the
    real failure handler.
    """
    eng, store, a, ha, pid, sid = _scan(env, zip_bytes({"README.md": b"# nothing to analyse\n"}), "key-ord-0001")
    with eng.begin() as c:
        job = leases.claim_next(c, "w1", NOW, 60)
    racer = eng.connect()
    tx = racer.begin()
    try:
        # the competing writer is a separate review of the same project, so the scan under test keeps its own run
        account = racer.execute(text("SELECT account_id FROM projects WHERE id=:p"), {"p": pid}).scalar_one()
        rival = racer.execute(
            text("INSERT INTO reviews(project_id,request_digest,idempotency_key,requested_by) "
                 "VALUES (:p,'d','idem-ord-0001',:a) RETURNING id"), {"p": pid, "a": account}).scalar_one()
        other = racer.execute(
            text("INSERT INTO review_runs(project_id,review_id) VALUES (:p,:r) RETURNING id"), {"p": pid, "r": rival},
        ).scalar_one()
        racer.execute(
            text("INSERT INTO reports(project_id,run_id,schema_version,projection_digest,payload_ref,report_date,ordinal) "
                 "VALUES (:p,:r,2,:d,'inline:{}',:day,1)"),
            {"p": pid, "r": other, "d": "a" * 64, "day": NOW.date()},
        )
        stale = create_engine(eng.url, isolation_level="REPEATABLE READ")
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                attempt = Attempt(
                              engine=stale,
                              job=job,
                              store=store,
                              reg=load_registry(),
                              limits=load_limits(),
                              tool_root=TOOL_ROOT,
                              now=NOW,
                          )
                pending = pool.submit(process_job, attempt)
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline and not _a_backend_is_waiting_on_a_lock(eng):
                    time.sleep(0.05)
                assert _a_backend_is_waiting_on_a_lock(eng), "the publish never reached the reports insert"
                tx.commit()
                assert pending.result(timeout=60) == "failed:ordinal_conflict"
        finally:
            stale.dispose()
    finally:
        if tx.is_active:
            tx.rollback()
        racer.close()
    st = _status(a, pid, sid)
    assert st["state"] == "failed" and a.get(f"/v1/projects/{pid}/scans/{sid}/status").json()["state"] == "failed"
    assert st["failure"]["code"] == "ordinal_conflict" and st["failure"]["stage"] == "validation"
    # the words the user reads stay the generic ones: the collision is our fault and there is nothing for them to act on
    assert st["failure"]["message"] == pub.REASON_MESSAGES["internal_error"]
    # and nothing was published: no report, no findings, no report to download
    assert st["report_available"] is False
    assert a.get(f"/v1/projects/{pid}/scans/{sid}/findings").json()["items"] == []
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM reports WHERE run_id=:r"), {"r": job.run_id}).scalar_one() == 0
