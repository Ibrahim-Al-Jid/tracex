"""The running application can dispatch model units: a scan names a connection and the worker builds the seam.

A fake provider answers (it returns text that is not the agents' JSON, so every agent ends ``invalid_model_output``).
That is enough to prove the wiring: the call went through the gateway under the review's shared budget and its usage
row was written under the agent run. A real provider is not exercised here (see known-gaps).
"""

from __future__ import annotations

from functools import partial
from pathlib import Path

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from tests.test_api_flow import SECRET, env, fixture_zip, setup_project, zip_bytes  # noqa: F401
from tests.test_status_contract import SEMGREP

from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.infrastructure.secrets.store import LocalSecretStore
from tracex.intelligence.models.gateway import create_gateway
from tracex.intelligence.models.selector import ModelSelector
from tracex.modules.model_connections.verification import is_current_ready
from tracex.modules.reviews.model_wiring import seam_for_run
from tracex.worker.main import run_once


def _gateway(eng, tmp_path):
    limits = load_limits()
    return create_gateway(ModelSelector.load(None), LocalSecretStore(tmp_path / "sec", SECRET.encode()), limits, development=True,
                          is_current_ready=partial(is_current_ready, eng))


def _ready_connection(cl, h) -> str:
    cid = cl.post("/v1/model-connections", json={"provider": "fake", "api_key": "TXCANARY-wiring-key"}, headers=h).json()["id"]
    assert cl.post(f"/v1/model-connections/{cid}/verify", headers=h).json()["status"] == "ready"
    return cid


def _scan(cl, h, pid, aid, key, **extra):
    return cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid, **extra}, headers={**h, "Idempotency-Key": key})


def test_scan_creation_accepts_only_the_callers_ready_connection(env):  # noqa: F811
    eng, _, login = env
    a, ha = login("a")
    b, hb = login("b")
    pid, aid, _, _ = setup_project(a, ha, zip_bytes({"a.js": b"1"}))
    other = _ready_connection(b, hb)
    pending = a.post("/v1/model-connections", json={"provider": "fake", "api_key": "TXCANARY-pending-key"}, headers=ha).json()["id"]
    assert _scan(a, ha, pid, aid, "wire-key-0001", model_connection_id=other).status_code == 404  # someone else's: not found
    assert _scan(a, ha, pid, aid, "wire-key-0002", model_connection_id="not-an-id").status_code == 404
    r = _scan(a, ha, pid, aid, "wire-key-0003", model_connection_id=pending)
    assert r.status_code == 422 and "not ready" in r.json()["message"]
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM reviews")).scalar_one() == 0, "a refused scan leaves nothing behind"
    own = _ready_connection(a, ha)
    ok = _scan(a, ha, pid, aid, "wire-key-0004", model_connection_id=own)
    assert ok.status_code == 202
    with eng.connect() as c:
        assert str(c.execute(text("SELECT model_connection_id FROM reviews")).scalar_one()) == own
    # the same key with a different connection is a different request, not a silent replay
    assert _scan(a, ha, pid, aid, "wire-key-0004").status_code == 409


def test_no_connection_means_no_seam_and_a_revoked_one_means_none(env, tmp_path):  # noqa: F811
    eng, _, login = env
    a, ha = login("a")
    pid, aid, _, _ = setup_project(a, ha, zip_bytes({"a.js": b"1"}))
    gateway = _gateway(eng, tmp_path)
    _scan(a, ha, pid, aid, "wire-key-0005")
    with eng.connect() as c:
        run = c.execute(text("SELECT id FROM review_runs")).scalar_one()
    assert seam_for_run(eng, gateway, pid, run) is None  # type: ignore[arg-type]
    with eng.begin() as c:  # the first scan is finished, so the account's active-scan quota is free again
        c.execute(text("UPDATE review_runs SET state='cancelled', ended_at=now()"))
    cid = _ready_connection(a, ha)
    assert _scan(a, ha, pid, aid, "wire-key-0006", model_connection_id=cid).status_code == 202
    with eng.connect() as c:
        run2 = c.execute(text("SELECT rr.id FROM review_runs rr JOIN reviews r ON r.id=rr.review_id "
                              "WHERE r.model_connection_id IS NOT NULL")).scalar_one()
    seam = seam_for_run(eng, gateway, pid, run2)  # type: ignore[arg-type]
    assert seam is not None and seam.model.provider == "fake" and seam.share_code is False
    assert a.delete(f"/v1/model-connections/{cid}", headers=ha).status_code in (200, 204)
    assert seam_for_run(eng, gateway, pid, run2) is None  # type: ignore[arg-type]


@SEMGREP
@pytest.mark.parametrize("named", [True, False])
def test_worker_dispatches_model_units_only_for_a_scan_that_named_a_connection(env, tmp_path, named):  # noqa: F811
    eng, store, login = env
    a, ha = login("a")
    pid, aid, _, _ = setup_project(a, ha, fixture_zip("positive"))
    extra = {"model_connection_id": _ready_connection(a, ha)} if named else {}
    sid = _scan(a, ha, pid, aid, "wire-key-0007", **extra).json()["scan_id"]
    settings = Settings(session_secret=SecretStr(SECRET), analyzer_tool_root=Path("/tmp/sg"))
    state = run_once(eng, settings, load_limits(), store, "w1", gateway=_gateway(eng, tmp_path))
    assert state in ("completed", "partial")
    with eng.connect() as c:
        usage = c.execute(text("SELECT provider, status, agent_run_id, charged_tokens FROM model_usage")).fetchall()
        agent_runs = c.execute(text("SELECT count(*) FROM agent_runs WHERE agent_id IS NOT NULL")).scalar_one()
    st = a.get(f"/v1/projects/{pid}/scans/{sid}/status").json()
    if not named:
        assert usage == [] and agent_runs == 0 and st["agents"] == []
    else:
        assert usage and all(u.provider == "fake" and u.agent_run_id is not None and u.charged_tokens > 0 for u in usage)
        assert any(x["model_calls"] >= 1 for x in st["agents"])
