"""A tool that names verdicts and names none leaves nothing behind in the published report (ERR-14).

The unit cases decide what a missing verdict means; this one checks that the decision survives publication: the
limitation a reader meets names the tool, and no coverage row claims the check executed. The findings-only tool is the
contrasting contract and is asserted separately, because the two are distinguished by what their output can say, not by
how many ids one run happened to return.
"""

from __future__ import annotations

from typing import Any

from pydantic import SecretStr
from tests.conftest import TOOL_ROOT
from tests.test_api_flow import NOW, env, setup_project, zip_bytes  # noqa: F401  (the shared PostgreSQL-backed fixture)

from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.deterministic.dispatch.runner import ToolResult
from tracex.engine.stages import static as static_stage
from tracex.worker.main import run_once

SECRET = "s" * 40


def _settings() -> Settings:
    return Settings(session_secret=SecretStr(SECRET), analyzer_tool_root=TOOL_ROOT)


def _run(engine: Any, store: Any, login: Any, files: dict[str, bytes], key: str) -> dict[str, Any]:
    client, headers = login("a")
    pid, aid, _, _ = setup_project(client, headers, zip_bytes(files))
    sid = client.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid},
                      headers={**headers, "Idempotency-Key": key}).json()["scan_id"]
    limits = load_limits()
    run_once(engine, _settings(), limits, store, "w1", lambda: NOW)
    return {"client": client, "pid": pid, "sid": sid,
            "report": client.get(f"/v1/projects/{pid}/scans/{sid}/report").json()}


def test_a_verdict_capable_tool_that_names_no_check_leaves_no_execution_and_says_so(env, monkeypatch) -> None:  # noqa: F811
    eng, store, login = env

    def empty_verdicts(*_a: object, **_k: object) -> ToolResult:
        # trivy's own contract: it names per-check verdicts, and this run named none.
        return ToolResult("trivy", "0.77.0", "ok", 1, 1, 0, checks_seen=frozenset(), scanned_paths=None,
                          names_verdicts=True, reports_checks=False)

    monkeypatch.setattr(static_stage, "run_registered_tool", empty_verdicts)
    out = _run(eng, store, login, {"main.tf": b'resource "aws_s3_bucket" "b" {\n  bucket = "x"\n}\n'},
               "err14-pub-0001")
    report = out["report"]
    notes = [line for line in report["limitations"] if "does not claim exhaustive reporting" in line]
    assert notes and all("trivy" in line for line in notes), report["limitations"]
    # The omission itself: no coverage row exists for this capability, so nothing claims it executed.
    assert [r for r in report["coverage"]["records"] if r["check_id"].startswith("CAP-WK-039")] == []


def test_a_findings_only_tool_that_names_no_check_keeps_its_rows_and_adds_no_note(env, monkeypatch) -> None:  # noqa: F811
    eng, store, login = env

    def findings_only(*_a: object, **_k: object) -> ToolResult:
        # semgrep reports findings, not a per-check verdict, so an empty report is not a verdict about every rule.
        return ToolResult("semgrep", "1.187.0", "ok", 1, 1, 0, checks_seen=frozenset(), scanned_paths=None,
                          names_verdicts=False, reports_checks=False)

    monkeypatch.setattr(static_stage, "run_registered_tool", findings_only)
    source = b"const express = require('express');\nconst app = express();\napp.get('/', (q, r) => r.send('ok'));\n"
    manifest = b'{"name": "fixture", "dependencies": {"express": "^4.18.2", "express-session": "^1.17.3"}}'
    out = _run(eng, store, login, {"app.js": source, "package.json": manifest}, "err14-pub-0002")
    report = out["report"]
    # The branch does not fire for this contract: no limitation is added, so nothing was inferred from its silence.
    assert not [line for line in report["limitations"] if "does not claim exhaustive reporting" in line]
    # And the row this tool's silence produced is still an execution: the state is asserted, not the row's existence.
    executed = [r for r in report["coverage"]["records"] if r["check_id"] == "CAP-WK-001-express-session"]
    assert [r["state"] for r in executed] == ["executed"], executed
