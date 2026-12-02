"""Integration: upload bytes -> worker job -> real Semgrep in the sandbox -> findings -> report. No mocks of the tool."""
from __future__ import annotations

import io
import json
import shutil
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from tests.conftest import alembic_config
from tests.helpers import make_world

from tracex.core.limits import load_limits, repo_root
from tracex.infrastructure.jobs import leases
from tracex.infrastructure.storage.objects import LocalObjectStore
from tracex.intelligence.tools.registry import load_registry
from tracex.modules.reviews.pipeline import process_job

NOW = datetime(2026, 1, 1, tzinfo=UTC)
TOOL_ROOT = Path("/tmp/sg")
pytestmark = pytest.mark.skipif(not (TOOL_ROOT / "bin" / "semgrep").exists() or shutil.which("bwrap") is None,
                                reason="needs semgrep at /tmp/sg (see docs/foundation) and bubblewrap")


def _zip_dir(d: Path) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for f in sorted(d.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(d).as_posix())
    return b.getvalue()


def _setup(fresh_db_url, tmp_path, fixture: str):
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    w = make_world(eng, with_job=True)
    data = _zip_dir(repo_root() / "rules" / "configuration" / "fixtures" / fixture)
    store = LocalObjectStore(tmp_path / "obj")
    key = f"projects/{w['project_id']}/artifacts/a.zip"
    so = store.put(key, data)
    with eng.begin() as c:
        art = c.execute(text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,'zip','x') RETURNING id"),
                        {"p": w["project_id"], "a": w["asset_id"]}).scalar_one()
        c.execute(text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
                       "VALUES (:p,:a,:k,:v,:d,:s)"),
                  {"p": w["project_id"], "a": art, "k": key, "v": so.version, "d": so.digest, "s": so.size})
        job = leases.claim_next(c, "w1", NOW, 60)
    return eng, w, store, job


def test_positive_fixture_produces_finding_and_report(fresh_db_url, tmp_path):
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    state = process_job(eng, job, store, load_registry(), load_limits(), TOOL_ROOT, NOW)
    assert state == "completed"
    with eng.connect() as c:
        rep = json.loads(c.execute(text("SELECT payload_ref FROM reports")).scalar_one()[len("inline:"):])
        assert len(rep["findings"]) == 1 and rep["findings"][0]["weakness_id"] == "WK-001"
        assert rep["findings"][0]["validation_state"] == "needs_review"
        assert c.execute(text("SELECT state FROM review_runs")).scalar_one() == "completed"
        assert c.execute(text("SELECT state FROM jobs")).scalar_one() == "succeeded"
        assert c.execute(text("SELECT severity FROM risk_assessments")).scalar_one() == "unassessed"
        cov = {r.check_id: (r.state, r.reason) for r in c.execute(text("SELECT check_id, state, reason FROM coverage_records"))}
        assert cov["CAP-WK-001-express-session"] == ("executed", None)
        # the fixture imports express-session and nothing else: the checks for other middleware are not applicable, with a reason
        assert cov["CAP-WK-016-cors-any-origin-credentials"][0] == "not_applicable"
        assert "cors" in cov["CAP-WK-016-cors-any-origin-credentials"][1]
        ev = c.execute(text("SELECT locator, content_digest FROM evidence")).one()
        assert "snippet" not in json.dumps(ev.locator) and len(ev.content_digest) == 64
        # the code index is stored for the snapshot and summarised in the report (TRX-24)
        assert c.execute(text("SELECT count(*) FROM indexed_files WHERE parse_state='parsed'")).scalar_one() == 1
        assert c.execute(text("SELECT count(*) FROM indexed_symbols WHERE kind='module'")).scalar_one() == 1
        assert rep["code_index"]["files_by_state"] == {"parsed": 1}


def test_clean_fixture_has_no_findings_but_coverage(fresh_db_url, tmp_path):
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "clean")
    assert process_job(eng, job, store, load_registry(), load_limits(), TOOL_ROOT, NOW) == "completed"
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM findings")).scalar_one() == 0
        assert c.execute(text("SELECT count(*) FROM coverage_records")).scalar_one() == len(load_registry().capabilities)


def test_cancelled_run_is_not_published(fresh_db_url, tmp_path):
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    with eng.begin() as c:
        c.execute(text("UPDATE review_runs SET state='cancelled', ended_at=now()"))
    assert process_job(eng, job, store, load_registry(), load_limits(), TOOL_ROOT, NOW) == "cancelled"
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM reports")).scalar_one() == 0
        assert c.execute(text("SELECT state FROM jobs")).scalar_one() == "cancelled"


def test_stale_worker_cannot_publish(fresh_db_url, tmp_path):
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    with eng.begin() as c:
        leases.claim_next(c, "w2", datetime(2026, 1, 1, 1, tzinfo=UTC), 60)  # reclaimed
    with pytest.raises(leases.StaleLease):
        process_job(eng, job, store, load_registry(), load_limits(), TOOL_ROOT, NOW)
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM reports")).scalar_one() == 0


MEASURED_SEMGREP_VIRTUAL_FLOOR = 2_700_000_000  # bytes; measured 1 Dec 2026: 2.4 GB fails, 2.6 GB passes (ADR-016)


def test_memory_ceiling_keeps_headroom_over_measured_semgrep_floor() -> None:
    """The CI flake was Semgrep failing at a marginal address-space ceiling with exit 2 and no explanation."""
    assert load_limits().analyzer_memory_bytes >= 2 * MEASURED_SEMGREP_VIRTUAL_FLOOR


def test_semgrep_memory_starvation_is_reported_with_its_cause(tmp_path) -> None:
    """Below the floor the run must fail loudly with the tool's own explanation, never a bare exit code."""
    import json
    import subprocess
    import sys

    repo = repo_root()
    out = tmp_path / "out"
    out.mkdir()
    req = tmp_path / "req.json"
    req.write_text(json.dumps({
        "profile": "static-offline", "tool_id": "semgrep", "source_dir": str(repo / "rules/configuration/fixtures/positive"),
        "rules_dir": str(repo / "rules/configuration"), "output_dir": str(out), "tool_root": str(TOOL_ROOT),
        "targets": ["app.js"], "limits": {"memory_bytes": 1_073_741_824}}))
    proc = subprocess.run([sys.executable, str(repo / "analyzer-runtime/runner/runner.py"), "--request", str(req)],
                          capture_output=True, text=True, check=False, timeout=120)
    res = json.loads(proc.stdout.strip().splitlines()[-1])
    assert res["status"] == "failed" and res["exit_code"] == 2
    assert "semgrep-core exited" in res["stderr_tail"]  # --quiet used to hide this
    assert res["limits"]["memory_bytes"] == 1_073_741_824 and "peak_rss_kb" in res and "signal" in res
