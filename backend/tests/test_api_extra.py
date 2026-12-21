"""Model connections (secret handling), findings, evidence and export."""
from __future__ import annotations

import asyncio
import hashlib
import logging
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import AsyncMock

import httpx2
import openai
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from tests.conftest import TOOL_ROOT
from tests.test_api_flow import env, fixture_zip, setup_project, zip_bytes  # noqa: F401
from tests.test_foundation_units import NOW

import pdf_text
from tracex.agents.models.providers import OpenAIProvider, OpenRouterProvider
from tracex.core.limits import load_limits
from tracex.deterministic.catalog import load_registry
from tracex.engine.run import Attempt, process_job
from tracex.infrastructure.jobs import leases

KEY = "TXCANARY-abcdef123456"


def test_connection_never_returns_or_logs_the_key(env, caplog, tmp_path):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    caplog.set_level(logging.DEBUG)
    r = cl.post("/v1/model-connections", json={"provider": "fake", "api_key": KEY}, headers=h)
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "pending_verification"  # Blueprint 04: not usable until verified with the provider
    cid = r.json()["id"]
    v = cl.post(f"/v1/model-connections/{cid}/verify", headers=h)
    assert v.status_code == 200 and v.json()["status"] == "ready"
    assert cl.post(f"/v1/model-connections/{cid}/verify", headers=h).json()["status"] == "ready"  # idempotent
    cid = r.json()["id"]
    listing = cl.get("/v1/model-connections")
    models = cl.get(f"/v1/model-connections/{cid}/models")
    assert models.json()["items"] == ["fake-small", "fake-large"]
    for body in (r.text, listing.text, models.text, caplog.text):
        assert "TXCANARY" not in body and "secret://" not in body
    with eng.connect() as c:
        ref = c.execute(text("SELECT secret_ref FROM model_connections")).scalar_one()
        dump = str(c.execute(text("SELECT to_jsonb(m) FROM model_connections m")).all())
        audit_rows = str(c.execute(text("SELECT to_jsonb(a) FROM audit_events a")).all())
    assert ref.startswith("secret://") and "TXCANARY" not in dump and "TXCANARY" not in audit_rows


def test_connection_validation_ownership_and_revoke(env):  # noqa: F811
    eng, _, login = env
    a, ha = login("a")
    b, hb = login("b")
    assert a.post("/v1/model-connections", json={"provider": "unsupported", "api_key": KEY}, headers=ha).status_code == 422
    assert a.post("/v1/model-connections", json={"provider": "fake", "api_key": "short"}, headers=ha).status_code == 422
    cid = a.post("/v1/model-connections", json={"provider": "fake", "api_key": KEY}, headers=ha).json()["id"]
    assert b.get(f"/v1/model-connections/{cid}/models").status_code == 404
    assert b.delete(f"/v1/model-connections/{cid}", headers=hb).status_code == 404
    assert b.get("/v1/model-connections").json()["items"] == []
    assert a.delete(f"/v1/model-connections/{cid}", headers=ha).status_code == 204
    assert a.get(f"/v1/model-connections/{cid}/models").status_code == 404
    assert a.post("/v1/model-connections", json={"provider": "fake", "api_key": KEY}).status_code == 403  # no CSRF


def test_secret_roundtrip_and_deletion(env):  # noqa: F811
    eng, objstore, login = env
    cl, h = login("a")
    cl.post("/v1/model-connections", json={"provider": "fake", "api_key": KEY}, headers=h)
    with eng.connect() as c:
        ref = c.execute(text("SELECT secret_ref FROM model_connections")).scalar_one()
    from tracex.infrastructure.secrets.store import LocalSecretStore, SecretStoreMissing
    store = LocalSecretStore(objstore.root.parent / "sec", b"y" * 40)
    assert store.get(ref) == KEY
    cid = cl.get("/v1/model-connections").json()["items"][0]["id"]
    cl.delete(f"/v1/model-connections/{cid}", headers=h)
    with pytest.raises(SecretStoreMissing):
        store.get(ref)


@pytest.mark.parametrize(("provider", "adapter"), [("openai", OpenAIProvider), ("openrouter", OpenRouterProvider)])
def test_real_provider_verification_controls_readiness(env, monkeypatch, caplog, provider, adapter):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    response = httpx2.Response(401, request=httpx2.Request("GET", "https://api.openai.com/v1/models/test"))
    verify = AsyncMock(side_effect=[openai.APIStatusError(KEY, response=response, body=None), None])
    monkeypatch.setattr(adapter, "verify", verify)
    created = cl.post("/v1/model-connections", json={"provider": provider, "api_key": KEY}, headers=h)
    assert created.status_code == 201
    cid = created.json()["id"]
    assert created.json()["status"] == "pending_verification"
    verify.assert_not_awaited()
    invalid = cl.post(f"/v1/model-connections/{cid}/verify", headers=h)
    assert invalid.status_code == 200 and invalid.json()["status"] == "invalid"
    assert invalid.json()["error_code"] == "authentication_failed"
    assert invalid.json()["verified_at"] is not None and invalid.json()["duration_ms"] >= 0
    assert KEY not in invalid.json()["message"]
    listed = cl.get("/v1/model-connections").json()["items"][0]
    assert listed["status"] == "invalid" and listed["verified_at"] is not None
    rotated_key = "rotated-synthetic-value"
    rotated = cl.post(f"/v1/model-connections/{cid}/rotate", json={"api_key": rotated_key}, headers=h)
    assert rotated.status_code == 200 and rotated.json()["status"] == "pending_verification"
    assert rotated.json()["verified_at"] is None and rotated.json()["error_code"] is None
    ready = cl.post(f"/v1/model-connections/{cid}/verify", headers=h)
    assert ready.status_code == 200 and ready.json()["status"] == "ready"
    assert verify.await_args.args[0] == rotated_key
    assert cl.get("/v1/model-connections").json()["items"][0]["status"] == "ready"
    assert not any(value in invalid.text + ready.text + caplog.text for value in (KEY, rotated_key, "secret://"))
    with eng.connect() as conn:
        assert conn.execute(text("SELECT status FROM model_connections")).scalar_one() == "ready"


def test_in_flight_verification_cannot_survive_rotation(env, monkeypatch):  # noqa: F811
    eng, _, login = env
    client, headers = login("a")
    started, release = Event(), Event()
    replacement = "synthetic-replacement-value"

    async def verify(self, key, model, timeout):
        if key == KEY:
            started.set()
            assert await asyncio.to_thread(release.wait, 8)
        else:
            assert key == replacement

    monkeypatch.setattr(OpenRouterProvider, "verify", verify)
    created = client.post("/v1/model-connections", json={"provider": "openrouter", "api_key": KEY}, headers=headers)
    cid = created.json()["id"]
    path = f"/v1/model-connections/{cid}"

    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(client.post, f"{path}/verify", headers=headers)
        try:
            assert started.wait(5)
            listed = client.get("/v1/model-connections").json()["items"][0]
            assert listed["status"] == "verifying" and listed["verified_at"] is None
            overlap = client.post(f"{path}/verify", headers=headers)
            assert overlap.status_code == 409 and "already in progress" in overlap.json()["message"]
            rotated = client.post(f"{path}/rotate", json={"api_key": replacement}, headers=headers)
            assert rotated.status_code == 200 and rotated.json()["status"] == "pending_verification"
            current = client.post(f"{path}/verify", headers=headers)
            assert current.status_code == 200 and current.json()["status"] == "ready"
        finally:
            release.set()
        assert pending.result(timeout=5).status_code == 409

    with eng.connect() as conn:
        row = conn.execute(text("SELECT status, verification_attempt_id, verification_deadline FROM model_connections")).one()
    assert (row.status, row.verification_attempt_id, row.verification_deadline) == ("ready", None, None)


def test_expired_verification_can_be_reclaimed(env):  # noqa: F811
    eng, _, login = env
    client, headers = login("a")
    cid = client.post("/v1/model-connections", json={"provider": "fake", "api_key": KEY}, headers=headers).json()["id"]
    with eng.begin() as conn:
        conn.execute(text(
            "UPDATE model_connections SET status='verifying', verification_attempt_id=gen_random_uuid(), "
            "verification_deadline=clock_timestamp()-interval '1 second'"
        ))
    response = client.post(f"/v1/model-connections/{cid}/verify", headers=headers)
    assert response.status_code == 200 and response.json()["status"] == "ready"


def test_export_requires_finished_scan(env):  # noqa: F811
    _, _, login = env
    cl, h = login("a")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    sid = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers={**h, "Idempotency-Key": "key-ex-0001"}).json()["scan_id"]
    assert cl.get(f"/v1/projects/{pid}/scans/{sid}/export").status_code == 409
    assert cl.get(f"/v1/projects/{pid}/scans/{sid}/findings").json()["items"] == []
    assert cl.get(f"/v1/projects/{pid}/scans/{sid}/findings/not-an-id").status_code == 404


@pytest.mark.skipif(not (TOOL_ROOT / "bin" / "semgrep").exists(), reason="needs semgrep at /tmp/sg")
def test_findings_evidence_export_after_real_scan(env):  # noqa: F811
    eng, store, login = env
    a, ha = login("a")
    b, hb = login("b")
    pid, aid, _, _ = setup_project(a, ha, fixture_zip("positive"))
    sid = a.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers={**ha, "Idempotency-Key": "key-ex-0002"}).json()["scan_id"]
    with eng.begin() as c:
        job = leases.claim_next(c, "w1", NOW, 60)
    assert process_job(Attempt(
                           engine=eng,
                           job=job,
                           store=store,
                           reg=load_registry(),
                           limits=load_limits(),
                           tool_root=TOOL_ROOT,
                           now=NOW,
                       )) == "completed"
    items = a.get(f"/v1/projects/{pid}/scans/{sid}/findings").json()["items"]
    assert [i["weakness_id"] for i in items] == ["WK-001"]
    f = items[0]
    # CAP-WK-001 is supported, so this finding is validated and its assessment is no longer held at triage
    assert f["severity"] == "medium" and f["priority"] == "P2" and f["evidence"]
    ev = f["evidence"][0]
    assert set(ev) == {"id", "locator", "content_digest", "source_kind"} and len(ev["content_digest"]) == 64
    assert a.get(f"/v1/projects/{pid}/scans/{sid}/findings/{f['finding_id']}").json() == f
    exp = a.get(f"/v1/projects/{pid}/scans/{sid}/export")
    assert exp.status_code == 200 and "attachment" in exp.headers["content-disposition"]
    assert exp.json()["format"] == "tracex-export-4"
    pdf = a.get(f"/v1/projects/{pid}/scans/{sid}/report.pdf")
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    assert "attachment" in pdf.headers["content-disposition"] and pdf.content.startswith(b"%PDF-1.7")
    # The name is the project, the day and, when it is not the first of that day, its number. No format id in it.
    disposition = pdf.headers["content-disposition"]
    assert 'filename="TraceX-' in disposition and disposition.rstrip('"').endswith(".pdf")
    assert "tracex-export" not in disposition and "report-" not in disposition
    # The paper and the JSON come from one stored body, so the finding on the page is the finding in the export.
    drawn = pdf_text.text(pdf.content)
    assert f['finding_id'][:8] in drawn and "Page 1 of" in drawn
    rep = a.get(f"/v1/projects/{pid}/scans/{sid}/report").json()
    assert exp.json()["report"] == rep and exp.json()["report"]["coverage"]["records"]
    assert [x["finding_id"] for x in rep["findings"]] == [x["finding_id"] for x in items]
    for path in ("findings", "export", f"findings/{f['finding_id']}"):
        assert b.get(f"/v1/projects/{pid}/scans/{sid}/{path}").status_code == 404


@pytest.mark.skipif(not (TOOL_ROOT / "bin" / "semgrep").exists(), reason="needs semgrep at /tmp/sg")
def test_worker_entrypoint_run_once(env):  # noqa: F811
    from pydantic import SecretStr

    from tracex.core.settings import Settings
    from tracex.worker.main import run_once
    eng, store, login = env
    cl, h = login("a")
    settings = Settings(session_secret=SecretStr("y" * 40), analyzer_tool_root=TOOL_ROOT)
    assert run_once(eng, settings, load_limits(), store, "w1", lambda: NOW) is None
    pid, aid, _, _ = setup_project(cl, h, fixture_zip("positive"))
    sid = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers={**h, "Idempotency-Key": "key-wk-0001"}).json()["scan_id"]
    assert run_once(eng, settings, load_limits(), store, "w1", lambda: NOW) == "completed"
    assert cl.get(f"/v1/projects/{pid}/scans/{sid}/status").json()["state"] == "completed"
    with pytest.raises(RuntimeError):
        run_once(eng, Settings(session_secret=SecretStr("y" * 40)), load_limits(), store, "w1", lambda: NOW)


def test_model_connection_states_match_blueprint(env):  # noqa: F811
    from sqlalchemy.exc import IntegrityError
    eng = env[0]
    with eng.begin() as c:
        acc = c.execute(text("INSERT INTO accounts(email,display_name) VALUES ('s-state@x.test','n') RETURNING id")).scalar_one()
        states = ("pending_verification", "ready", "unavailable", "revoked", "invalid",
                  "rate_limited", "timeout", "malformed_response", "model_not_available", "error")
        for st in states:
            c.execute(text("INSERT INTO model_connections(account_id,provider,secret_ref,status) VALUES (:a,'fake','r',:s)"),
                      {"a": acc, "s": st})
        # verifying is a real state, but only with its claim: the status check alone would accept it.
        c.execute(text("INSERT INTO model_connections(account_id,provider,secret_ref,status,verification_attempt_id,"
                       "verification_deadline) VALUES (:a,'fake','r','verifying',gen_random_uuid(),now()+interval '10 seconds')"),
                  {"a": acc})
    for bad in ("pending", "verified", "failed"):
        with pytest.raises(IntegrityError), eng.begin() as c:
            c.execute(text("INSERT INTO model_connections(account_id,provider,secret_ref,status) VALUES (:a,'fake','r',:s)"),
                      {"a": acc, "s": bad})
    # A state outside the list is rejected by the status constraint itself, which is what this test is about.
    with pytest.raises(IntegrityError) as rejected, eng.begin() as c:
        c.execute(text("INSERT INTO model_connections(account_id,provider,secret_ref,status) VALUES (:a,'fake','r','verified')"),
                  {"a": acc})
    assert "ck_model_connections_status" in str(rejected.value)


def _publish_and_ordinal(env, cl, h, project_id: str, asset_id: str, key: str) -> int:  # noqa: F811
    """Publish the positive fixture through the real path, and return the number that publish was stamped with."""
    eng, store = env[0], env[1]
    reg, limits = load_registry(), load_limits()
    upload = cl.post(f"/v1/projects/{project_id}/upload-intents", headers=h,
                     json={"asset_id": asset_id, "expected_size": len(fixture_zip("positive")),
                           "expected_digest": hashlib.sha256(fixture_zip("positive")).hexdigest()})
    assert upload.status_code == 201, upload.text
    assert cl.put(upload.json()["upload_url"], headers=h, content=fixture_zip("positive")).status_code == 204
    assert cl.post(f"/v1/projects/{project_id}/artifacts/finalize", headers=h,
                   json={"intent_id": upload.json()["id"]}).status_code in (200, 201)
    cl.post(f"/v1/projects/{project_id}/scans", json={"asset_id": asset_id}, headers={**h, "Idempotency-Key": key})
    with eng.begin() as c:
        job = leases.claim_next(c, "w1", NOW, 60)
    process_job(Attempt(engine=eng, job=job, store=store, reg=reg, limits=limits, tool_root=TOOL_ROOT, now=NOW))
    with eng.connect() as c:
        return c.execute(text("SELECT ordinal FROM reports WHERE run_id=:r"), {"r": job.run_id}).scalar_one()


def test_two_publishes_on_one_day_are_numbered(env):  # noqa: F811
    """The number that names a downloaded file is stamped at publish, so two reports cannot share it."""
    cl, h = env[2]("a")
    pid, aid, _, _ = setup_project(cl, h, fixture_zip("positive"))
    assert _publish_and_ordinal(env, cl, h, pid, aid, "key-ord-0001") == 1
    assert _publish_and_ordinal(env, cl, h, pid, aid, "key-ord-0002") == 2


def test_a_failed_publish_leaves_the_next_number_free(env):  # noqa: F811
    """A publish that fails rolls back and leaves no row, so the next one takes the number it would have taken."""
    eng = env[0]
    cl, h = env[2]("a")
    pid, aid, _, _ = setup_project(cl, h, fixture_zip("positive"))
    assert _publish_and_ordinal(env, cl, h, pid, aid, "key-ord-0001") == 1
    with eng.begin() as c:
        before = c.execute(text("SELECT count(*) FROM reports WHERE project_id=:p"), {"p": pid}).scalar_one()
    with pytest.raises(IntegrityError), eng.begin() as c:
        c.execute(text("INSERT INTO reports(project_id,run_id,schema_version,projection_digest,payload_ref,"
                       "report_date,ordinal) VALUES (:p,"
                       "(SELECT id FROM review_runs WHERE project_id=:p LIMIT 1),1,:d,'inline:{}',current_date,1)"),
                  {"p": pid, "d": "c" * 64})
    with eng.connect() as c:
        after = c.execute(text("SELECT count(*) FROM reports WHERE project_id=:p"), {"p": pid}).scalar_one()
    assert after == before
