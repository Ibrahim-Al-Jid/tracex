"""API flow: asset -> upload -> finalize -> scan (idempotent) -> worker -> report; cancellation; rejection paths."""
from __future__ import annotations

import hashlib
import io
import shutil
import zipfile
from pathlib import Path

import pytest
from alembic import command
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from tests.conftest import TOOL_ROOT, alembic_config
from tests.helpers import KeyedClient
from tests.test_foundation_units import NOW
from tests.tool_requirements import tool_reason

from tracex.api.app import create_app
from tracex.core.limits import load_limits, repo_root
from tracex.core.settings import Settings
from tracex.deterministic.catalog import config_digest, load_registry
from tracex.engine.run import Attempt, process_job
from tracex.infrastructure.jobs import leases
from tracex.infrastructure.observability import metrics
from tracex.infrastructure.storage.objects import LocalObjectStore
from tracex.modules.identity import sessions
from tracex.security.session_policy import COOKIE_NAME, csrf_for, hash_token

needs_semgrep = pytest.mark.skipif(
    not (TOOL_ROOT / "bin" / "semgrep").exists() or shutil.which("bwrap") is None,
    reason=tool_reason("semgrep", bubblewrap=True))

ORIGIN = "https://localhost"
SECRET = "y" * 40


def zip_bytes(files: dict[str, bytes]) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for k, v in files.items():
            # A fixed entry timestamp. writestr stamps the current time, so two calls a second apart
            # returned different bytes and any test that built an intent from one call and uploaded
            # another call's bytes failed on the digest.
            z.writestr(zipfile.ZipInfo(k, date_time=(1980, 1, 1, 0, 0, 0)), v)
    return b.getvalue()


@pytest.fixture()
def env(fresh_db_url, tmp_path):
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    store = LocalObjectStore(tmp_path / "obj")
    app = create_app(eng, Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                              secret_store_dir=tmp_path / "sec"), load_limits(),
                     clock=lambda: NOW, store=store)

    def login(subject):
        with eng.begin() as c:
            acc = c.execute(text("INSERT INTO accounts(email) VALUES (:s || '@x.test') RETURNING id"), {"s": subject}).scalar_one()
            tok = sessions.create_session(c, acc, NOW, 3600)
        cl = KeyedClient(app, base_url=ORIGIN)
        cl.cookies.set(COOKIE_NAME, tok)
        return cl, {"Origin": ORIGIN, "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(tok))}

    yield eng, store, login
    eng.dispose()


def upload(cl, h, pid, aid, data):
    r = cl.post(f"/v1/projects/{pid}/upload-intents", headers=h,
                json={"asset_id": aid, "expected_size": len(data), "expected_digest": hashlib.sha256(data).hexdigest()})
    assert r.status_code == 201, r.text
    iid = r.json()["id"]
    assert cl.put(r.json()["upload_url"], headers=h, content=data).status_code == 204
    return iid, cl.post(f"/v1/projects/{pid}/artifacts/finalize", headers=h, json={"intent_id": iid})


def setup_project(cl, h, data):
    pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    aid = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": "repo"}, headers=h).json()["id"]
    iid, fin = upload(cl, h, pid, aid, data)
    return pid, aid, iid, fin


def test_the_fixture_archive_carries_no_clock() -> None:
    """Two calls to the archive builder are two calls: an entry stamped with the current time made the bytes, and so the
    digest, differ between the intent a test creates and the body it uploads."""
    with zipfile.ZipFile(io.BytesIO(zip_bytes({"a.js": b"x=1"}))) as z:
        assert z.infolist()[0].date_time == (1980, 1, 1, 0, 0, 0)


def fixture_zip(name):
    """The one file the old rules/configuration fixture held, read from the check that owns it.

    A file, not a folder: walking a folder that had moved zipped nothing and the scan then ran over an empty archive,
    which is how this helper kept passing after the folder was deleted. Reading the file raises instead.
    """
    f = repo_root() / "catalog" / "checks" / "CAP-WK-001-express-session" / "fixtures" / name / "app.js"
    return zip_bytes({f.name: f.read_bytes()})


def test_upload_finalize_and_no_reuse(env):
    _, _, login = env
    cl, h = login("a")
    pid, aid, iid, fin = setup_project(cl, h, zip_bytes({"a.js": b"x=1"}))
    assert fin.status_code == 201
    assert cl.post(f"/v1/projects/{pid}/artifacts/finalize", headers=h, json={"intent_id": iid}).status_code == 409
    assert cl.put(f"/v1/projects/{pid}/upload-intents/{iid}/content", headers=h, content=b"x").status_code == 409


def test_upload_digest_mismatch_and_bad_archive(env):
    _, _, login = env
    cl, h = login("a")
    pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    aid = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": "repo"}, headers=h).json()["id"]
    good = zip_bytes({"a.js": b"1"})
    r = cl.post(f"/v1/projects/{pid}/upload-intents", headers=h,
                json={"asset_id": aid, "expected_size": len(good), "expected_digest": hashlib.sha256(good).hexdigest()}).json()
    mismatch = cl.put(r["upload_url"], headers=h, content=b"A" * len(good))
    assert mismatch.status_code == 422
    # The code, not only the status: a wrong digest is refused as `unprocessable`, which is the same contract the
    # browser case pins, and it distinguishes this refusal from the archive rule below, which answers `archive_rejected`.
    assert mismatch.json()["code"] == "unprocessable"
    # No artifact version is listed for this project immediately after the refusal. Read here, before the cases below
    # archive anything, so the emptiness is this refusal's and cannot be satisfied or spoiled by a later step.
    assert cl.get(f"/v1/projects/{pid}/artifacts", headers=h).json()["items"] == []
    evil = zip_bytes({"../x.js": b"1"})
    iid, fin = upload(cl, h, pid, aid, evil)
    assert fin.status_code == 422 and "rejected" in fin.json()["message"]
    assert cl.post(f"/v1/projects/{pid}/artifacts/finalize", headers=h, json={"intent_id": iid}).status_code == 409


def test_cross_account_cannot_touch_assets_or_scans(env):
    _, _, login = env
    a, ha = login("a")
    b, hb = login("b")
    pid, aid, _, _ = setup_project(a, ha, zip_bytes({"a.js": b"1"}))
    assert b.post(f"/v1/projects/{pid}/assets", json={"identifier": "z"}, headers=hb).status_code == 404
    assert b.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers={**hb, "Idempotency-Key": "k" * 12}).status_code == 404


def test_scan_idempotency_and_cancel(env):
    eng, _, login = env
    cl, h = login("a")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    hk = {**h, "Idempotency-Key": "key-0000001"}
    r1 = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers=hk)
    assert r1.status_code == 202 and "Idempotency-Replayed" not in r1.headers
    r2 = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers=hk)
    assert r2.status_code == 202 and r2.json() == r1.json()  # same result, no second scan
    assert r2.headers["Idempotency-Replayed"] == "true"
    aid2 = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": "other"}, headers=h).json()["id"]
    assert cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid2}, headers=hk).status_code == 409
    # A missing Idempotency-Key is a 422 on every mutation; tests/test_idempotency.py covers each route.
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM jobs")).scalar_one() == 1
    sid = r1.json()["scan_id"]
    assert cl.get(f"/v1/projects/{pid}/scans/{sid}/status").json()["state"] == "queued"
    assert cl.post(f"/v1/projects/{pid}/scans/{sid}/cancel", headers=h).status_code == 202
    assert cl.post(f"/v1/projects/{pid}/scans/{sid}/cancel", headers=h).status_code == 409  # terminal
    assert cl.get(f"/v1/projects/{pid}/scans/{sid}/report").status_code == 409


def test_scan_without_artifact_rejected(env):
    _, _, login = env
    cl, h = login("a")
    pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    aid = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": "repo"}, headers=h).json()["id"]
    assert cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers={**h, "Idempotency-Key": "k" * 12}).status_code == 422


@pytest.mark.skipif(not Path("/tmp/sg/bin/semgrep").exists(), reason="needs semgrep at /tmp/sg")
@needs_semgrep
def test_full_flow_through_api_worker_and_back(env):
    eng, store, login = env
    cl, h = login("a")
    pid, aid, _, _ = setup_project(cl, h, fixture_zip("positive"))
    sid = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers={**h, "Idempotency-Key": "key-e2e-001"}).json()["scan_id"]
    with eng.begin() as c:
        job = leases.claim_next(c, "w1", NOW, 60)
    assert process_job(Attempt(
                           engine=eng,
                           job=job,
                           store=store,
                           reg=load_registry(),
                           limits=load_limits(),
                           tool_root=Path("/tmp/sg"),
                           now=NOW,
                       )) == "completed"
    assert cl.get(f"/v1/projects/{pid}/scans/{sid}/status").json()["state"] == "completed"
    rep = cl.get(f"/v1/projects/{pid}/scans/{sid}/report").json()
    assert [f["weakness_id"] for f in rep["findings"]] == ["WK-001"]


@needs_semgrep
def test_a_scan_records_the_config_it_ran_with(env):
    """The manifest holds the limits digest the request applied; each tool run holds the digest of
    the tool and the checks it could report on.

    Neither is read back by an endpoint yet: the manifest read belongs to the stage that exposes it, so this test pins
    what the two columns mean, and a later change cannot quietly repoint either one.
    """
    eng, store, login = env
    cl, h = login("a")
    reg, limits = load_registry(), load_limits()
    pid, aid, _, _ = setup_project(cl, h, fixture_zip("positive"))
    cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers={**h, "Idempotency-Key": "key-man-0001"})
    with eng.begin() as c:
        job = leases.claim_next(c, "w1", NOW, 60)
    assert process_job(Attempt(engine=eng, job=job, store=store, reg=reg, limits=limits, tool_root=Path("/tmp/sg"), now=NOW)) == "completed"
    with eng.connect() as c:
        manifest = c.execute(text("SELECT config_digest FROM run_manifests WHERE run_id=:r"), {"r": job.run_id}).scalar_one()
        runs = c.execute(text("SELECT tool_id, config_digest FROM tool_runs WHERE run_id=:r"), {"r": job.run_id}).all()
    assert manifest == hashlib.sha256(limits.model_dump_json().encode()).hexdigest()
    assert runs, "the fixture runs at least one tool"
    for run in runs:
        checks_here = [cid for cid, cap in reg.capabilities.items() if cap["tool_id"] == run.tool_id]
        assert run.config_digest == config_digest(reg, run.tool_id, checks_here)


@needs_semgrep
def test_the_report_names_the_artifact_version_the_scan_read(env):
    """Nothing linked a scan to the artifact version it reviewed: the report carried the normalized digest, which is a
    different key from the one inventory uses, so a coverage screen could not name the source version.

    The report now carries it, taken from the version this attempt opened rather than derived from the asset later. It is
    checked against the version recorded on the published snapshot, which is written from the same read.
    """
    eng, store, login = env
    cl, h = login("a")
    reg, limits = load_registry(), load_limits()
    pid, aid, _, _ = setup_project(cl, h, fixture_zip("positive"))
    cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers={**h, "Idempotency-Key": "key-av-0001"})
    sid = cl.get(f"/v1/projects/{pid}/scans").json()["items"][0]["scan_id"]
    with eng.begin() as c:
        job = leases.claim_next(c, "w1", NOW, 60)
    assert process_job(Attempt(engine=eng, job=job, store=store, reg=reg, limits=limits, tool_root=Path("/tmp/sg"), now=NOW)) == "completed"
    rep = cl.get(f"/v1/projects/{pid}/scans/{sid}/report").json()
    with eng.connect() as c:
        published = c.execute(text("SELECT artifact_version_id FROM source_snapshots WHERE project_id=:p"),
                              {"p": pid}).scalar_one()
    assert rep["artifact_version_id"] == str(published)
    assert rep["snapshot_digest"]


@needs_semgrep
def test_the_report_carries_the_manifest_the_run_was_configured_with(env):
    """F0-8: the run manifest was written on every scan and read by nothing.

    The report now carries it, so a reader can check a finding against the versions and limits that produced it, and
    the counters the metrics module recorded for the same run are readable next to it. The manifest reference is the
    row this run wrote, not a second copy of it.
    """
    eng, store, login = env
    cl, h = login("a")
    reg, limits = load_registry(), load_limits()
    pid, aid, _, _ = setup_project(cl, h, fixture_zip("positive"))
    cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers={**h, "Idempotency-Key": "key-man-0002"})
    sid = cl.get(f"/v1/projects/{pid}/scans").json()["items"][0]["scan_id"]
    with eng.begin() as c:
        job = leases.claim_next(c, "w1", NOW, 60)
    assert process_job(Attempt(engine=eng, job=job, store=store, reg=reg, limits=limits, tool_root=Path("/tmp/sg"), now=NOW)) == "completed"
    rep = cl.get(f"/v1/projects/{pid}/scans/{sid}/report").json()
    with eng.connect() as c:
        row = c.execute(text("SELECT id, schema_version, classifier_version, versions, budgets, config_digest "
                             "FROM run_manifests WHERE run_id=:r"), {"r": job.run_id}).mappings().one()
        manifest_id = c.execute(text("SELECT manifest_id FROM review_runs WHERE id=:r"),
                                {"r": job.run_id}).scalar_one()
    assert rep["manifest"] == {"id": str(row["id"]), "schema_version": row["schema_version"],
                               "classifier_version": row["classifier_version"], "versions": row["versions"],
                               "budgets": row["budgets"], "config_digest": row["config_digest"]}
    assert rep["manifest"]["id"] == str(manifest_id), "the report points at the run's own manifest row"
    assert rep["manifest"]["config_digest"] == hashlib.sha256(limits.model_dump_json().encode()).hexdigest()
    # The same run is visible in the counters, so an operator reads numbers and provenance from the same record.
    counters = metrics.snapshot()
    assert counters, "the run recorded counters"
    assert any(name.startswith("http_request_seconds") or name.startswith("queue_age") for name in counters)


@needs_semgrep
def test_blueprint_read_endpoints_and_rename(env):
    eng, store, login = env
    cl, h = login("a")
    pid, aid, _, _ = setup_project(cl, h, fixture_zip("positive"))
    assert cl.patch(f"/v1/projects/{pid}", json={"name": "renamed"}, headers=h).json()["name"] == "renamed"
    assert [a["id"] for a in cl.get(f"/v1/projects/{pid}/assets").json()["items"]] == [aid]
    arts = cl.get(f"/v1/projects/{pid}/artifacts").json()["items"]
    assert len(arts) == 1 and arts[0]["asset_id"] == aid
    sid = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers={**h, "Idempotency-Key": "key-read-001"}).json()["scan_id"]
    assert [s["scan_id"] for s in cl.get(f"/v1/projects/{pid}/scans").json()["items"]] == [sid]
    assert cl.get(f"/v1/projects/{pid}/scans/{sid}/status").json()["state"] == "queued"
    with eng.begin() as c:
        job = leases.claim_next(c, "w1", NOW, 60)
    assert process_job(Attempt(
                           engine=eng,
                           job=job,
                           store=store,
                           reg=load_registry(),
                           limits=load_limits(),
                           tool_root=Path("/tmp/sg"),
                           now=NOW,
                       )) == "completed"
    fs = cl.get(f"/v1/projects/{pid}/scans/{sid}/findings").json()["items"]
    eid = fs[0]["evidence"][0]["id"]
    ev = cl.get(f"/v1/projects/{pid}/scans/{sid}/evidence/{eid}").json()
    assert set(ev) == {"id", "locator", "content_digest", "source_kind"}
    assert cl.get(f"/v1/projects/{pid}/scans/{sid}/evidence/{aid}").status_code == 404
    b, hb = login("b")
    assert b.get(f"/v1/projects/{pid}/scans/{sid}/evidence/{eid}").status_code == 404
    assert b.get(f"/v1/projects/{pid}/artifacts").status_code == 404
