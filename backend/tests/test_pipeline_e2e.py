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
from tests.conftest import NOW, TOOL_ROOT, alembic_config, run_attempt  # noqa: E402
from tests.helpers import make_world
from tests.tool_requirements import tool_reason

# The fixed clock and the installed tool root live in conftest now, beside the run setup that needs them.
from helpers import pin_scope
from tracex.core.limits import load_limits, repo_root
from tracex.deterministic.catalog import load_registry
from tracex.engine.run import process_job
from tracex.infrastructure.jobs import leases
from tracex.infrastructure.storage.objects import LocalObjectStore

pytestmark = pytest.mark.skipif(not (TOOL_ROOT / "bin" / "semgrep").exists() or shutil.which("bwrap") is None,
                                reason=tool_reason("semgrep", bubblewrap=True))


def _zip_dir(d: Path) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        files = [f for f in sorted(d.rglob("*")) if f.is_file()]
        # A folder that moved used to zip to an empty archive, and the scan then completed over nothing. Loud instead.
        assert files, f"nothing to zip under {d}"
        for f in files:
            z.write(f, f.relative_to(d).as_posix())
    return b.getvalue()


def _zip_file(f: Path) -> bytes:
    """One file, named as itself. Reading it raises when it is gone, which a folder walk does not."""
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.write(f, f.name)
    return b.getvalue()


def _setup(fresh_db_url, tmp_path, fixture: str | Path):
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    w = make_world(eng, with_job=True)
    # A bare fixture name means the express-session check's fixture, and only the file the old rules/ copy held: the
    # folder also carries variable.js, which is a second finding this test does not ask for. A path is used as given.
    if "/" in str(fixture):
        data = _zip_dir(Path(fixture))
    else:
        data = _zip_file(repo_root() / "catalog" / "checks" / "CAP-WK-001-express-session" / "fixtures" / fixture / "app.js")
    store = LocalObjectStore(tmp_path / "obj")
    key = f"projects/{w['project_id']}/artifacts/a.zip"
    so = store.put(key, data)
    with eng.begin() as c:
        art = c.execute(text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,'zip','x') RETURNING id"),
                        {"p": w["project_id"], "a": w["asset_id"]}).scalar_one()
        c.execute(text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
                       "VALUES (:p,:a,:k,:v,:d,:s)"),
                  {"p": w["project_id"], "a": art, "k": key, "v": so.version, "d": so.digest, "s": so.size})
        pin_scope(c, project_id=w["project_id"], run_id=w["run_id"])
        job = leases.claim_next(c, "w1", NOW, 60)
    return eng, w, store, job


def _plain_world(fresh_db_url, tmp_path):
    """A run whose zip holds no supported source, with `tool_root` an empty directory: nothing can be executed.

    The whole-tree secrets checks still apply to the one text file in it, so those checks are recorded as failed
    rather than as never applicable, and the run is `partial`; what no tool running buys is that semgrep and
    bubblewrap are not needed to exercise the stage bookkeeping.

    It lived in ``test_d6_recovery.py`` until phase 4 deleted the model-unit tests from it; the stage-row tests in
    ``test_r15_proofs.py`` need the same empty world and not the unit path.
    """
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("notes/readme.txt", "plain text, nothing to analyse")
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    w = make_world(eng, with_job=True)
    store = LocalObjectStore(tmp_path / "obj")
    key = f"projects/{w['project_id']}/artifacts/a.zip"
    so = store.put(key, buf.getvalue())
    with eng.begin() as c:
        art = c.execute(text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,'zip','x') RETURNING id"),
                        {"p": w["project_id"], "a": w["asset_id"]}).scalar_one()
        version = c.execute(text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
                                 "VALUES (:p,:a,:k,:v,:d,:s) RETURNING id"),
                            {"p": w["project_id"], "a": art, "k": key, "v": so.version, "d": so.digest, "s": so.size}).scalar_one()
        pin_scope(c, project_id=w["project_id"], run_id=w["run_id"], artifact_version_id=version)
        job = leases.claim_next(c, "w1", NOW, 60)
    return eng, w, store, job


#: The checks that execute on the express-session positive fixture. Every capability the catalogue holds is either named
#: here or exempt with a reason in tests/test_e2e_expectations_cover_the_catalogue.py, so a capability added to the
#: catalogue fails that test rather than a CI cycle.
POSITIVE_FIXTURE_EXECUTED = {
    "CAP-WK-001-express-session", "CAP-WK-014-express-session-httponly",
    "CAP-WK-025-aws-access-token", "CAP-WK-025-generic-api-key",
    "CAP-WK-035-gcp-api-key", "CAP-WK-036-github-pat",
    "CAP-WK-036-github-fine-grained-pat", "CAP-WK-036-gitlab-pat",
    "CAP-WK-037-private-key", "CAP-WK-038-connection-uri-password",
}


def test_positive_fixture_produces_finding_and_report(fresh_db_url, tmp_path):
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    state = process_job(run_attempt(eng, job, store))
    assert state == "completed"
    with eng.connect() as c:
        rep = json.loads(c.execute(text("SELECT payload_ref FROM reports")).scalar_one()[len("inline:"):])
        assert len(rep["findings"]) == 1 and rep["findings"][0]["weakness_id"] == "WK-001"
        assert rep["findings"][0]["validation_state"] == "validated"  # CAP-WK-001 is supported, so E3 holds
        assert c.execute(text("SELECT state FROM review_runs")).scalar_one() == "completed"
        assert c.execute(text("SELECT state FROM jobs")).scalar_one() == "succeeded"
        risk = c.execute(text("SELECT severity, priority, confidence, policy_version FROM risk_assessments")).one()
        # the finding is validated (CAP-WK-001 is supported), so the assessment is no longer held at triage
        assert tuple(risk) == ("medium", "P2", "high", "risk-policy-3")
        cov = {r.check_id: (r.state, r.reason) for r in c.execute(text("SELECT check_id, state, reason FROM coverage_records"))}
        # the fixture imports express-session and nothing else: both session-cookie checks ran, and the checks for the
        # other middleware are not applicable, each with the package it would need named in the reason (R1.2 C6).
        # The secrets checks apply to every file and gitleaks reads the whole tree, so they all run here too: the two
        # from PR 3, and the five the pinned rule set added in 1.4 (the cloud and forge token rules, the private key
        # rule and the fine-grained token rule).
        executed = {check for check, (state, _) in cov.items() if state == "executed"}
        assert executed == POSITIVE_FIXTURE_EXECUTED
        assert cov["CAP-WK-001-express-session"] == ("executed", None)
        assert cov["CAP-WK-015-errorhandler-unconditional"][0] == "not_applicable"
        assert "errorhandler" in cov["CAP-WK-015-errorhandler-unconditional"][1]
        assert cov["CAP-WK-016-cors-any-origin-credentials"][0] == "not_applicable"
        assert "cors" in cov["CAP-WK-016-cors-any-origin-credentials"][1]
        # Every observation a scan writes names the check that ships its rule and the fingerprint of that rule as it
        # was when the row was made (step 0.1): a NULL here would send a reader back to the registry for an answer the
        # row is supposed to carry.
        rows = c.execute(text("SELECT capability_id, rule_fingerprint FROM observations")).all()
        assert rows and all(r.capability_id and r.rule_fingerprint for r in rows), rows
        ev = c.execute(text("SELECT locator, content_digest FROM evidence")).one()
        assert "snippet" not in json.dumps(ev.locator) and len(ev.content_digest) == 64
        # the code index is stored for the snapshot and summarised in the report (TRX-24)
        assert c.execute(text("SELECT count(*) FROM indexed_files WHERE parse_state='parsed'")).scalar_one() == 1
        assert rep["code_index"]["files_by_state"] == {"parsed": 1}


def test_a_real_scan_keeps_the_code_block_in_the_stored_report(fresh_db_url, tmp_path):
    """The block is read at publish from the snapshot the scan ran on, so the snapshot has to outlive publication.

    A test that calls attach_snippets with a live path cannot catch this: it never sees the directory the pipeline
    removes. This runs the pipeline end to end and reads the stored body, which is what the report and its PDF render.
    """
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    assert process_job(run_attempt(eng, job, store)) == "completed"
    with eng.connect() as c:
        rep = json.loads(c.execute(text("SELECT payload_ref FROM reports")).scalar_one()[len("inline:"):])
    finding = rep["findings"][0]
    assert finding["snippet_status"] == "shown"
    block = finding["snippet"]
    assert block is not None and block["verification"] == "digest_verified"
    assert block["path"] == "app.js"
    assert block["lines"], block
    assert [line["number"] for line in block["lines"]] == list(range(block["start_line"], block["end_line"] + 1))
    assert any(line["offending"] for line in block["lines"]), block
    # The limitation that named the missing block on every real scan is gone, because there is nothing missing.
    assert not any("show no block" in line for line in rep["limitations"]), rep["limitations"]


def test_clean_fixture_has_no_findings_but_coverage(fresh_db_url, tmp_path):
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "clean")
    assert process_job(run_attempt(eng, job, store)) == "completed"
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM findings")).scalar_one() == 0
        # one record per registered capability: WK-001 executed, the package.json checks not applicable, and the
        # dependency task skipped with a reason because this fixture has no lockfile (see test_dependency_scan.py)
        rows = {r.check_id: (r.state, r.reason) for r in c.execute(text("SELECT check_id,state,reason FROM coverage_records"))}
        assert len(rows) == len(load_registry().capabilities)
        assert rows["CAP-WK-001-express-session"] == ("executed", None)


def test_cancelled_run_is_not_published(fresh_db_url, tmp_path):
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    with eng.begin() as c:
        c.execute(text("UPDATE review_runs SET state='cancelled', ended_at=now()"))
    assert process_job(run_attempt(eng, job, store)) == "cancelled"
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM reports")).scalar_one() == 0
        assert c.execute(text("SELECT state FROM jobs")).scalar_one() == "cancelled"


def test_stale_worker_cannot_publish(fresh_db_url, tmp_path):
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    with eng.begin() as c:
        leases.claim_next(c, "w2", datetime(2026, 1, 1, 1, tzinfo=UTC), 60)  # reclaimed
    with pytest.raises(leases.StaleLease):
        process_job(run_attempt(eng, job, store))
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
        "profile": "static-offline", "tool_id": "semgrep",
        "source_dir": str(repo / "catalog/checks/CAP-WK-001-express-session/fixtures/positive"),
        "rules_dir": str(repo / "catalog/checks/CAP-WK-001-express-session/rules"), "output_dir": str(out),
        "tool_root": str(TOOL_ROOT),
        "targets": ["app.js"], "limits": {"memory_bytes": 1_073_741_824}}))
    proc = subprocess.run([sys.executable, str(repo / "sandbox/runner/runner.py"), "--request", str(req)],
                          capture_output=True, text=True, check=False, timeout=120)
    res = json.loads(proc.stdout.strip().splitlines()[-1])
    assert res["status"] == "failed" and res["exit_code"] == 2
    assert "semgrep-core exited" in res["stderr_tail"]  # --quiet used to hide this
    assert res["limits"]["memory_bytes"] == 1_073_741_824 and "peak_rss_kb" in res and "signal" in res


def test_two_distinct_problems_in_one_file_are_two_findings_with_stable_identity(fresh_db_url, tmp_path):
    fixture = Path(__file__).parent / "fixtures" / "pipeline" / "two_sessions"
    eng, w, store, job = _setup(fresh_db_url, tmp_path, str(fixture))
    assert process_job(run_attempt(eng, job, store)) == "completed"
    with eng.connect() as c:
        rep = json.loads(c.execute(text("SELECT payload_ref FROM reports")).scalar_one()[len("inline:"):])
        assert len(rep["findings"]) == 2
        assert len({f["fingerprint"] for f in rep["findings"]}) == 2
        assert all(f["merged_observations"] == 1 for f in rep["findings"])
        assert c.execute(text("SELECT count(*) FROM findings")).scalar_one() == 2
        assert c.execute(text("SELECT count(*) FROM finding_occurrences")).scalar_one() == 2
    # Identity is derived from the weakness, the file and the rule, with the ordinal ranking the findings of that rule in
    # that file by line, so it can be recomputed without the run. The third argument is the rule now, not the enclosing
    # function: both problems come from the same semgrep rule on the same file, so the ordinals separate them (ERR-17).
    from tracex.modules.findings.identity import fingerprint

    rule = "tracex.wk-001.session-cookie-secure-false"
    expected = {fingerprint("WK-001", "app.js", rule, 0), fingerprint("WK-001", "app.js", rule, 1)}
    assert {f["fingerprint"] for f in rep["findings"]} == expected
