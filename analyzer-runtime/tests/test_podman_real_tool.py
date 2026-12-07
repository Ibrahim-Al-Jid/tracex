"""A real Semgrep scan through the Podman backend, with the worker image as the tool image.

Runs only when TRACEX_TEST_BACKEND=podman and TRACEX_TEST_TOOL_IMAGE names an image that holds Semgrep under /opt/sg
(backend/Dockerfile.worker). It is a separate variable from TRACEX_ANALYZER_IMAGE on purpose: the isolation suite
runs with a probe image that has no tools, and this test must not pick that one up. The positive configuration fixture must yield WK-001, the same check the Docker stack's
scan smoke makes.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
RUNNER = REPO / "analyzer-runtime" / "runner" / "runner.py"

pytestmark = [pytest.mark.isolation, pytest.mark.skipif(
    os.environ.get("TRACEX_TEST_BACKEND") != "podman" or not os.environ.get("TRACEX_TEST_TOOL_IMAGE"),
    reason="needs TRACEX_TEST_BACKEND=podman and a tool image")]


def test_semgrep_finds_wk_001_through_podman(tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    request = {"profile": "static-offline", "tool_id": "semgrep", "tool_root": "/opt/sg",
               "source_dir": str(REPO / "engine/checks/CAP-WK-001-express-session/fixtures/positive"),
               "rules_dir": str(REPO / "engine/checks/CAP-WK-001-express-session/rules"),
               "output_dir": str(out), "targets": ["app.js"]}
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
        json.dump(request, fh)
    try:
        proc = subprocess.run([sys.executable, str(RUNNER), "--request", fh.name], capture_output=True, text=True,
                              timeout=600, env={**os.environ, "TRACEX_ANALYZER_BACKEND": "podman",
                                                          "TRACEX_ANALYZER_IMAGE": os.environ["TRACEX_TEST_TOOL_IMAGE"]})
    finally:
        os.unlink(fh.name)
    res = json.loads(proc.stdout.strip().splitlines()[-1])
    assert res["status"] == "ok" and res["backend"] == "podman", (res["status"], res.get("exit_code"), res.get("stderr_tail"), res.get("error"))
    ids = {r["check_id"] for r in json.loads((out / "semgrep.json").read_text())["results"]}
    assert any(i.endswith("wk-001-session-cookie-secure") or "wk-001" in i for i in ids), ids
