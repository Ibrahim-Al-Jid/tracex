"""Model connections (secret handling), findings, evidence and export."""
from __future__ import annotations

import logging
from pathlib import Path

import pytest
from sqlalchemy import text
from tests.test_api_flow import env, fixture_zip, setup_project, zip_bytes  # noqa: F401
from tests.test_foundation_units import NOW

from tracex.core.limits import load_limits
from tracex.infrastructure.jobs import leases
from tracex.intelligence.tools.registry import load_registry
from tracex.modules.reviews.pipeline import process_job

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
    assert a.post("/v1/model-connections", json={"provider": "openai", "api_key": KEY}, headers=ha).status_code == 422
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
    from tracex.infrastructure.secrets.store import LocalSecretStore
    store = LocalSecretStore(objstore.root.parent / "sec", b"y" * 40)
    assert store.get(ref) == KEY
    cid = cl.get("/v1/model-connections").json()["items"][0]["id"]
    cl.delete(f"/v1/model-connections/{cid}", headers=h)
    with pytest.raises(KeyError):
        store.get(ref)


def test_export_requires_finished_scan(env):  # noqa: F811
    _, _, login = env
    cl, h = login("a")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    sid = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers={**h, "Idempotency-Key": "key-ex-0001"}).json()["scan_id"]
    assert cl.get(f"/v1/projects/{pid}/scans/{sid}/export").status_code == 409
    assert cl.get(f"/v1/projects/{pid}/scans/{sid}/findings").json()["items"] == []
    assert cl.get(f"/v1/projects/{pid}/scans/{sid}/findings/not-an-id").status_code == 404


@pytest.mark.skipif(not Path("/tmp/sg/bin/semgrep").exists(), reason="needs semgrep at /tmp/sg")
def test_findings_evidence_export_after_real_scan(env):  # noqa: F811
    eng, store, login = env
    a, ha = login("a")
    b, hb = login("b")
    pid, aid, _, _ = setup_project(a, ha, fixture_zip("positive"))
    sid = a.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers={**ha, "Idempotency-Key": "key-ex-0002"}).json()["scan_id"]
    with eng.begin() as c:
        job = leases.claim_next(c, "w1", NOW, 60)
    assert process_job(eng, job, store, load_registry(), load_limits(), Path("/tmp/sg"), NOW) == "completed"
    items = a.get(f"/v1/projects/{pid}/scans/{sid}/findings").json()["items"]
    assert [i["weakness_id"] for i in items] == ["WK-001"]
    f = items[0]
    assert f["severity"] == "medium" and f["priority"] == "triage" and f["evidence"]
    ev = f["evidence"][0]
    assert set(ev) == {"id", "locator", "content_digest", "source_kind"} and len(ev["content_digest"]) == 64
    assert a.get(f"/v1/projects/{pid}/scans/{sid}/findings/{f['finding_id']}").json() == f
    exp = a.get(f"/v1/projects/{pid}/scans/{sid}/export")
    assert exp.status_code == 200 and "attachment" in exp.headers["content-disposition"]
    assert exp.json()["format"] == "tracex-export-2"
    rep = a.get(f"/v1/projects/{pid}/scans/{sid}/report").json()
    assert exp.json()["report"] == rep and exp.json()["report"]["coverage"]["records"]
    assert [x["finding_id"] for x in rep["findings"]] == [x["finding_id"] for x in items]
    for path in ("findings", "export", f"findings/{f['finding_id']}"):
        assert b.get(f"/v1/projects/{pid}/scans/{sid}/{path}").status_code == 404


@pytest.mark.skipif(not Path("/tmp/sg/bin/semgrep").exists(), reason="needs semgrep at /tmp/sg")
def test_worker_entrypoint_run_once(env):  # noqa: F811
    from pydantic import SecretStr

    from tracex.core.settings import Settings
    from tracex.worker.main import run_once
    eng, store, login = env
    cl, h = login("a")
    settings = Settings(session_secret=SecretStr("y" * 40), analyzer_tool_root=Path("/tmp/sg"))
    assert run_once(eng, settings, load_limits(), store, "w1", lambda: NOW) is None
    pid, aid, _, _ = setup_project(cl, h, fixture_zip("positive"))
    sid = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers={**h, "Idempotency-Key": "key-wk-0001"}).json()["scan_id"]
    assert run_once(eng, settings, load_limits(), store, "w1", lambda: NOW) == "completed"
    assert cl.get(f"/v1/projects/{pid}/scans/{sid}").json()["state"] == "completed"
    with pytest.raises(RuntimeError):
        run_once(eng, Settings(session_secret=SecretStr("y" * 40)), load_limits(), store, "w1", lambda: NOW)


def test_model_connection_states_match_blueprint(env):  # noqa: F811
    import pytest
    from sqlalchemy.exc import IntegrityError
    eng = env[0]
    with eng.begin() as c:
        acc = c.execute(text("INSERT INTO accounts(email,display_name) VALUES ('s-state@x.test','n') RETURNING id")).scalar_one()
        for st in ("pending_verification", "ready", "unavailable", "revoked"):
            c.execute(text("INSERT INTO model_connections(account_id,provider,secret_ref,status) VALUES (:a,'fake','r',:s)"),
                      {"a": acc, "s": st})
    for bad in ("pending", "verified", "failed"):
        with pytest.raises(IntegrityError), eng.begin() as c:
            c.execute(text("INSERT INTO model_connections(account_id,provider,secret_ref,status) VALUES (:a,'fake','r',:s)"),
                      {"a": acc, "s": bad})
