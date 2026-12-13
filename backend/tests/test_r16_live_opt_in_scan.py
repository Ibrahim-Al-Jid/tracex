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
3. in that run the source specialist (``AGT-001``) executed: the coverage record for ``agent:AGT-001`` says
   ``executed`` with no reason, and the report carries no degraded fallback for it;
4. the report holds a claim the policy validated at ``E3``;
5. the scan on the same account that names none finishes ``completed`` and its report says no model ran;
6. neither report, and nothing the test prints, holds the key.

The outcome is the assertion, not the journey. A run in which the specialist did not answer, or answered something the
schema refused, is ``partial`` and fails here: ``partial`` is the honest state for a model that answered badly
(``invalid_model_output``) or an endpoint that timed out (``model_unavailable``), and it is not a pass. A free
OpenRouter endpoint is shared and its compliance varies between calls, so a failing run says the endpoint did not do the
specialist's job that time; ``docs/records/live-runs/2026-12-06-live-run-specialist-completed.md`` records a run in
which it did.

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
from tests.tool_requirements import live_reason

from tracex.agents.models import wiring
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.infrastructure.storage.objects import LocalObjectStore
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
    reason=live_reason(LIVE, "TRACEX_TEST_<PROVIDER>_API_KEY", "semgrep", bubblewrap=True, root=TOOL_ROOT),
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
    catalogue = cl.get(f"/v1/model-connections/{connection_id}/models", headers=h)
    assert catalogue.status_code == 200, catalogue.text
    model_id = (catalogue.json()["items"] or catalogue.json()["free_items"])[0]  # a model the caller chooses, by name

    def scan_once(label: str, body: dict) -> tuple[str, dict]:
        pid, aid, _, _ = setup_project(cl, h, fixture_zip("positive"))
        scan = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid, **body},
                       headers={**h, "Idempotency-Key": f"live-scan-{label}"})
        assert scan.status_code == 202, scan.status_code
        _run_to_the_end(eng, settings, limits, store, factory)
        scan_id = scan.json()["scan_id"]
        state = cl.get(f"/v1/projects/{pid}/scans/{scan_id}/status").json()["state"]
        report = cl.get(f"/v1/projects/{pid}/scans/{scan_id}/report")
        assert report.status_code == 200
        return state, report.json()

    # A shared free endpoint answers the specialist's schema on some calls and not others: the same request came back
    # as an abstention that also carried an interpretation, which `specialist-output-1` refuses, on three of four
    # probes on 2026-12-06. The opted-in scan is therefore attempted up to three times and the test asserts the outcome
    # of a run that finished. A pipeline that cannot complete a specialist is `partial` every time and fails here,
    # which is the regression this test exists for.
    reports: dict[str, dict] = {}
    state = "partial"
    for attempt in range(3):
        state, reports["opted_in"] = scan_once(f"opted-{attempt}",
                                               {"model_connection_id": connection_id, "model_id": model_id})
        assert key not in json.dumps(reports["opted_in"])
        if state == "completed":
            break
    # `partial` means the specialist did not answer (invalid_model_output, model_unavailable) or was shown less than
    # its evidence, and a live run that ends there has not shown that a specialist completes.
    assert state == "completed", state
    state, reports["not_opted_in"] = scan_once("not-opted-in", {})
    assert key not in json.dumps(reports["not_opted_in"])
    assert state == "completed", state
    # A run record quotes the report, so the numbers can be checked by anyone. Off unless a path is named.
    if dump := os.environ.get("TRACEX_LIVE_DUMP"):
        Path(dump).write_text(json.dumps(reports["opted_in"], indent=1, sort_keys=True), encoding="utf-8")

    opted = reports["opted_in"]
    model = opted["model"]
    assert model["connection_id"] == connection_id and model["provider"] == provider
    assert model["calls"] >= 1 and model["charged_tokens"] > 0
    # No degraded fallback: a fallback is the marked static answer for an outage, so its presence means no specialist
    # answer came back at all.
    assert opted["fallbacks"] == [], opted["fallbacks"]
    specialist = next(r for r in opted["coverage"]["records"] if r["check_id"] == "agent:AGT-001")
    assert (specialist["state"], specialist["reason"]) == ("executed", None), specialist
    assert specialist["reviewed_count"] >= 1, specialist
    # A claim the policy validated at E3: every family predicate holds, which is the outcome the phase is about.
    assert any(f["validation_state"] == "validated" and f["validation"]["evidence_level"] == "E3"
               for f in opted["findings"]), [(f["weakness_id"], f["validation_state"]) for f in opted["findings"]]
    # Source really went to the model: the report would say so if a specialist was shown none of its observations.
    assert not any("was shown the source for 0 of" in line for line in opted["limitations"])
    assert reports["not_opted_in"]["model"] == {"connection_id": None, "provider": None, "calls": 0,
                                                "charged_tokens": 0, "stopped": False, "models": []}
