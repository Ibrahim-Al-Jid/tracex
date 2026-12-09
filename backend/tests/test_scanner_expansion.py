"""Regressions for a mixed project, Python inventory, and the new framework rules."""

import tempfile
from pathlib import Path

import pytest
from sqlalchemy import text
from tests.test_dependency_scan import REPO, TOOL_ROOT, _coverage, _report, needs_tools
from tests.test_pipeline_e2e import NOW, _setup

from tracex.core.limits import load_limits
from tracex.deterministic.catalog import load_registry
from tracex.deterministic.dispatch.failure import ToolFailure
from tracex.deterministic.dispatch.runner import run_registered_tool
from tracex.deterministic.plan import assemble_rule_dir, plan_scan
from tracex.engine import run as pipeline
from tracex.engine.stages import static as static_stage
from tracex.engine.run import Attempt, process_job
from tracex.modules.code_intelligence.indexer import index_snapshot
from tracex.modules.dependencies.lockfiles import parse_lockfile
from tracex.modules.ingestion.snapshot import Snapshot, SnapshotFile


@pytest.mark.parametrize(("filename", "content"), [
    ("requirements.txt", "Django==1.11.0\nDjango>=1.0\nDjango==1.*\n-r other.txt\n"),
    ("poetry.lock", '[[package]]\nname = "Django"\nversion = "1.11.0"\n'),
    ("Pipfile.lock", '{"default": {"Django": {"version": "==1.11.0"}}}'),
])
def test_inventory_indexes_exact_python_versions(filename, content):
    assert parse_lockfile(filename, content).packages == (("django", "1.11.0"),)


def test_python_index_links_django_views_and_flask_handlers(tmp_path):
    (tmp_path / "views.py").write_text("def home(request):\n    pass\n")
    (tmp_path / "urls.py").write_text("from django.urls import path\nfrom views import home\nurlpatterns = [path('', home)]\n")
    (tmp_path / "app.py").write_text("from flask import Flask\napp = Flask(__name__)\n@app.get('/')\ndef home():\n    pass\n")
    files = [SnapshotFile(path.name, "", path.stat().st_size, "python") for path in tmp_path.iterdir()]
    indexed = index_snapshot(Snapshot(tmp_path, "", files, []), 10000)
    assert "python-ast-1" in indexed.parser_version
    assert "django.urls" in indexed.summary()["external_modules"]
    routes = [edge for edge in indexed.edges if edge.relation == "handled_by"]
    assert len(routes) == 2 and all(edge.state == "resolved" for edge in routes)


@needs_tools
@pytest.mark.parametrize("state", ["positive", "clean"])
def test_registered_framework_fixtures_through_semgrep(tmp_path, state):
    reg = load_registry()
    frameworks = {"flask", "django", "fastify", "nestjs", "koa"}
    caps = [cap for cap in reg.capabilities.values() if frameworks.intersection(cap["frameworks"])]
    files = []
    for cap in caps:
        fixture = REPO / cap["fixtures"][state]
        for source in fixture.iterdir():
            path = Path(cap["id"]) / source.name
            target = tmp_path / path
            target.parent.mkdir(exist_ok=True)
            data = source.read_bytes()
            target.write_bytes(data)
            language = "python" if source.suffix == ".py" else "typescript"
            files.append(SnapshotFile(path.as_posix(), "", len(data), language))
    plan = plan_scan(reg, files, tmp_path, {"django", "flask", "flask_cors"})
    assert all(plan.capabilities[cap["id"]].state == "applicable" for cap in caps)
    with tempfile.TemporaryDirectory() as d:  # the rules of exactly these checks, as the pipeline assembles them
        scan = run_registered_tool(reg, "semgrep", tmp_path, TOOL_ROOT, load_limits(),
                                   targets=plan.targets,
                                   rules_dir=assemble_rule_dir(reg, [cap["id"] for cap in caps], Path(d)))
    assert not scan.notes
    assert {obs["rule_id"] for obs in scan.observations} == ({cap["rule_id"] for cap in caps} if state == "positive" else set())


@needs_tools
def test_explicit_pypi_targets_and_offline_matches(tmp_path):
    entries = {
        "requirements.txt": "Django==1.11.0\n",
        "poetry.lock": '[[package]]\nname = "Django"\nversion = "1.11.0"\n',
        "Pipfile.lock": '{"_meta": {}, "default": {"django": {"version": "==1.11.0"}}}',
        "go.mod": "module example.test/sample\nrequire example.test/package v1.0.0\n",
        ".osv-scanner.toml": "untrusted fixture text",
    }
    for name, content in entries.items():
        (tmp_path / name).write_text(content)
    targets = ["requirements.txt", "poetry.lock", "Pipfile.lock"]
    scan = run_registered_tool(load_registry(), "osv-scanner", tmp_path, TOOL_ROOT, load_limits(), targets=targets)
    assert set(scan.scanned_paths) == set(targets)
    assert {o["locator"]["path"] for o in scan.observations if o["rule_id"] == "osv.pypi.advisory-match"} == set(targets)


@needs_tools
def test_malformed_dependency_file_has_a_specific_failure_reason(tmp_path):
    (tmp_path / "Pipfile.lock").write_text("this is not JSON")
    with pytest.raises(ToolFailure) as error:
        run_registered_tool(load_registry(), "osv-scanner", tmp_path, TOOL_ROOT, load_limits())
    assert error.value.status == "dependency_file_unreadable"


@needs_tools
def test_one_failed_tool_publishes_successful_findings_and_failed_checks(fresh_db_url, tmp_path, monkeypatch):
    fixture = tmp_path / "mixed"
    fixture.mkdir()
    source = REPO / "catalog/checks/CAP-WK-001-express-session/fixtures/positive/app.js"
    (fixture / "app.js").write_bytes(source.read_bytes())
    (fixture / "package.json").write_text('{"dependencies":{"express-session":"1.18.2"}}')
    eng, _worker, store, job = _setup(fresh_db_url, tmp_path, fixture)
    real_tool = run_registered_tool

    def fail_internal(reg, tool_id, *args, **kwargs):
        if tool_id == "internal-checks":
            raise ToolFailure("failed", "do not expose raw diagnostics", {"exit_code": 1}, tool_id)
        return real_tool(reg, tool_id, *args, **kwargs)

    monkeypatch.setattr(static_stage, "run_registered_tool", fail_internal)
    attempt = Attempt(
                  engine=eng,
                  job=job,
                  store=store,
                  reg=load_registry(),
                  limits=load_limits(),
                  tool_root=TOOL_ROOT,
                  now=NOW,
                  parallelism=2,
              )
    assert process_job(attempt) == "partial"
    report = _report(eng)
    assert [f["weakness_id"] for f in report["findings"]] == ["WK-001"]
    assert report["coverage"]["counts"]["failed"] == 3
    assert "do not expose raw diagnostics" not in str(report)
    failed = _coverage(eng)["CAP-WK-003-npm-lifecycle-script"]
    assert failed[0] == "failed" and "internal-checks" in failed[1] and "exit 1" in failed[1]
    with eng.connect() as conn:
        assert conn.execute(text("select state from tool_runs where tool_id='internal-checks'")).scalar_one() == "failed"
