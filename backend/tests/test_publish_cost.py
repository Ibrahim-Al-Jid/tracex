"""Publishing a run upserts its findings together, not one round trip per finding.

``_publish`` used to upsert a ``findings`` row inside the cluster loop, so a run with a thousand findings made a
thousand round trips to answer one question. The run's fingerprints are known before the loop, so they are upserted
together and the loop reads the ids from that result.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from sqlalchemy import event, text
from tests.test_pipeline_e2e import NOW, TOOL_ROOT, _setup  # noqa: F401  the scan world this module drives
from tests.tool_requirements import tool_reason

from tracex.core.limits import load_limits
from tracex.intelligence.tools.registry import load_registry
from tracex.modules.reviews.pipeline import Attempt, process_job

pytestmark = pytest.mark.skipif(not (TOOL_ROOT / "bin" / "semgrep").exists() or shutil.which("bwrap") is None,
                                reason=tool_reason("semgrep", bubblewrap=True))


def _two_instance_fixture(tmp_path: Path) -> Path:
    """An app with the same weakness at two places, so the run publishes two findings."""
    fixture = tmp_path / "multi"
    fixture.mkdir()
    (fixture / "app.js").write_text(
        "const express = require('express');\n"
        "const session = require('express-session');\n"
        "const app = express();\n"
        "app.use(session({ secret: 'k', cookie: { secure: false, httpOnly: true } }));\n"
        + "// padding so the second instance is far from the first\n" * 12
        + "app.use(session({ secret: 'k2', cookie: { secure: false, httpOnly: true } }));\n"
        "module.exports = app;\n", encoding="utf-8")
    return fixture


def test_publishing_a_run_upserts_its_findings_in_one_statement(fresh_db_url, tmp_path) -> None:
    eng, _, store, job = _setup(fresh_db_url, tmp_path, _two_instance_fixture(tmp_path))
    seen: list[str] = []
    listener = lambda conn, cur, stmt, *_: seen.append(stmt)  # noqa: E731
    event.listen(eng, "before_cursor_execute", listener)
    try:
        assert process_job(Attempt(
                               engine=eng,
                               job=job,
                               store=store,
                               reg=load_registry(),
                               limits=load_limits(),
                               tool_root=TOOL_ROOT,
                               now=NOW,
                           )) == "completed"
    finally:
        event.remove(eng, "before_cursor_execute", listener)
    with eng.connect() as c:
        findings = c.execute(text("SELECT count(*) FROM findings")).scalar_one()
    assert findings >= 2, f"the fixture published {findings} finding(s); this test needs more than one to mean anything"
    upserts = [s for s in seen if "INSERT INTO findings" in s]
    assert len(upserts) == 1, f"{len(upserts)} finding upserts to publish {findings} findings"
