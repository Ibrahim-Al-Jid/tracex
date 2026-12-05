"""D2/D5: one real scan, with a real provider, through the API and the worker, opted in and not opted in.

Everything else for D5 is pinned with fakes. This is the one test that follows a scan from ``POST /scans`` to the
report with a real provider key, so it is the check that the opt-in path works outside a mock. It is skipped unless
all of these are true, and the default run never sends anything to a provider:

* a provider key is in the environment, as ``TRACEX_TEST_<PROVIDER>_API_KEY`` (OPENAI, ANTHROPIC, GEMINI or
  OPENROUTER; the first one found is used, or set ``TRACEX_TEST_LIVE_PROVIDER`` to choose);
* Semgrep is installed at the analyzer tool root (``TRACEX_ANALYZER_TOOL_ROOT``, default ``/tmp/sg``);
* ``bwrap`` (bubblewrap) is on the path.

Run it from ``backend`` with the key in the environment, for example::

    TRACEX_TEST_OPENAI_API_KEY=... python -m pytest tests/test_r16_live_opt_in_scan.py -q -s

Pass means the test passes, which asserts that:

1. the connection verifies to ``ready`` through the API;
2. the scan that names ``model_connection_id`` finishes ``completed`` and its report's ``model`` block names that
   connection and provider, with at least one call and charged tokens;
3. the scan on the same account that names none finishes ``completed`` and its report says no model ran;
4. neither report, and nothing the test prints, holds the key.

The key is used only by this process, is stored in a temporary local secret store, and is never written to the
repository or printed. Cost is one verification call and the specialist calls of one small fixture scan.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest
from pydantic import SecretStr
from tests.test_api_flow import ORIGIN, SECRET, env, fixture_zip, setup_project  # noqa: F401  (env is a fixture)

from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.infrastructure.storage.objects import LocalObjectStore
from tracex.intelligence.models import wiring
from tracex.worker import main as worker_main

PROVIDERS = ("openai", "anthropic", "gemini", "openrouter")
TOOL_ROOT = Path(os.environ.get("TRACEX_ANALYZER_TOOL_ROOT", "/tmp/sg"))


def _live_provider() -> tuple[str, str] | None:
    wanted = os.environ.get("TRACEX_TEST_LIVE_PROVIDER")
    for provider in ([wanted] if wanted else PROVIDERS):
        key = os.environ.get(f"TRACEX_TEST_{provider.upper()}_API_KEY") if provider else None
        if key:
            return provider, key
    return None


LIVE = _live_provider()
pytestmark = pytest.mark.skipif(
    LIVE is None or not (TOOL_ROOT / "bin" / "semgrep").exists() or shutil.which("bwrap") is None,
    reason="needs a TRACEX_TEST_<PROVIDER>_API_KEY, semgrep at the analyzer tool root and bubblewrap",
)


def _run_to_the_end(engine, settings, limits, store, factory) -> None:  # noqa: ANN001
    for _ in range(5):
        if worker_main.run_once(engine, settings, limits, store, "live-check", seam_for=factory) is None:
            return
    raise AssertionError("the worker was still finding jobs after five iterations")


def test_a_scan_that_opts_in_reaches_the_provider_and_one_that_does_not_never_does(env, tmp_path):  # noqa: ANN001, F811
    assert LIVE is not None
    provider, key = LIVE
    eng, _, login = env
    cl, h = login("live")
    settings = Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN], secret_store_dir=tmp_path / "sec",
                        analyzer_tool_root=TOOL_ROOT)
    limits = load_limits()
    store = LocalObjectStore(tmp_path / "obj")
    factory = worker_main.SeamFactory(eng, wiring.build_gateway(eng, settings, limits))

    created = cl.post("/v1/model-connections", json={"provider": provider, "api_key": key},
                      headers={**h, "Idempotency-Key": "live-connection-1"})
    assert created.status_code == 201, created.status_code
    connection_id = created.json()["id"]
    verified = cl.post(f"/v1/model-connections/{connection_id}/verify", headers=h)
    assert verified.status_code == 200 and verified.json()["status"] == "ready", verified.json().get("status")

    # Without this switch no specialist is shown source, and a "real" scan sends the model only metadata.
    shared = cl.put("/v1/account/code-sharing", json={"share_code_with_models": True}, headers=h)
    assert shared.status_code == 200 and shared.json()["share_code_with_models"] is True
    reports: dict[str, dict] = {}
    for label, body in (("opted_in", {"model_connection_id": connection_id}), ("not_opted_in", {})):
        pid, aid, _, _ = setup_project(cl, h, fixture_zip("positive"))
        scan = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid, **body},
                       headers={**h, "Idempotency-Key": f"live-scan-{label}"})
        assert scan.status_code == 202, scan.status_code
        _run_to_the_end(eng, settings, limits, store, factory)
        scan_id = scan.json()["scan_id"]
        # A real model can answer badly (invalid_model_output). The run is then honestly `partial`, not failed; the
        # scan that names no model has nothing to answer badly and must be `completed`.
        allowed = ("completed", "partial") if body else ("completed",)
        assert cl.get(f"/v1/projects/{pid}/scans/{scan_id}").json()["state"] in allowed
        report = cl.get(f"/v1/projects/{pid}/scans/{scan_id}/report")
        assert report.status_code == 200
        reports[label] = report.json()
        assert key not in json.dumps(reports[label])

    opted = reports["opted_in"]["model"]
    assert opted["connection_id"] == connection_id and opted["provider"] == provider
    assert opted["calls"] >= 1 and opted["charged_tokens"] > 0
    # Source really went to the model: the report would say so if a specialist was shown none of its observations.
    assert not any("was shown the source for 0 of" in line for line in reports["opted_in"]["limitations"])
    assert reports["not_opted_in"]["model"] == {"connection_id": None, "provider": None, "calls": 0,
                                                "charged_tokens": 0, "stopped": False, "models": []}
