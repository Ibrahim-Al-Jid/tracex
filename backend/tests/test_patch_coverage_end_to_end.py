"""The patch-coverage gate, end to end: real coverage files, real combine, real diff, real script.

Three times tonight the gate failed on this repository for a reason no unit test could see: a data file the artifact
uploader skipped because its name began with a dot, and a coverage report that names a file by its absolute path while the
diff names it relative to the repository. Both are properties of the transport between four processes, and the unit tests
hand `report()` dictionaries, so neither could fail there.

This runs the transport. Two coverage processes write the two files the workflow's shards write, `coverage combine` joins
them by name, `coverage json` writes the report, a temporary git repository provides a real diff, and the script runs as
a subprocess exactly as the job runs it. A change to any link - the file name, the upload filter, the path form, the diff
mapping - fails here in seconds.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tracex.core.limits import repo_root

REPO = repo_root()
SCRIPT = REPO / "scripts" / "patch_coverage.py"
WORKFLOW = REPO / ".github" / "workflows" / "ci.yml"
WORKERS = Path(__file__).resolve().parents[1] / "tests"  # the suite runs pytest from backend/


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def coverage_data(cwd: Path, data_file: Path, module: str, lines: int) -> None:
    """One coverage run in the shape a shard produces: a data file at an explicit path."""
    (cwd / f"use_{module}.py").write_text(
        f"from scripts.{module} import value\n\ndef test_value():\n    assert value() == {lines}\n", encoding="utf-8")
    subprocess.run([sys.executable, "-m", "coverage", "run", "-m", "pytest", f"use_{module}.py", "-q",
                    "-p", "no:cacheprovider"], cwd=cwd, check=True, capture_output=True, text=True,
                   env={"COVERAGE_FILE": str(data_file), "PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(cwd)})


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    """A repository with one committed module, and a second module added on the branch."""
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "user.email", "test@example.invalid")
    git(root, "config", "user.name", "test")
    # Under scripts/, which is one of the two trees the gate measures, so the run exercises the real filter too.
    (root / "scripts").mkdir()
    (root / "scripts" / "__init__.py").write_text("", encoding="utf-8")
    (root / "scripts" / "alpha.py").write_text("def value():\n    return 1\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-qm", "base")
    # The change under test: one covered line, and one that no test runs.
    (root / "scripts" / "alpha.py").write_text("def value():\n    return 1\n\ndef added():\n    return 2\n",
                                               encoding="utf-8")
    (root / "scripts" / "beta.py").write_text("def value():\n    return 3\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-qm", "the change under test")
    return root


def run_gate(project: Path, coverage_json: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), "--coverage-json", str(coverage_json), "--base", "HEAD~1"],
                          cwd=project, capture_output=True, text=True, check=False,
                          env={"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(project)})


def test_the_transport_works_and_the_gate_refuses_an_added_line_that_never_ran(project: Path) -> None:
    data = project / "data"
    data.mkdir()
    # Two shards, two files, the names the workflow gives them.
    coverage_data(project, data / "coverage.1", "alpha", 1)
    coverage_data(project, data / "coverage.2", "alpha", 1)
    combined = data / ".coverage"
    subprocess.run([sys.executable, "-m", "coverage", "combine", str(data / "coverage.1"), str(data / "coverage.2")],
                   cwd=project, check=True, capture_output=True, text=True,
                   env={"COVERAGE_FILE": str(combined), "PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(project)})
    report = project / "coverage.json"
    subprocess.run([sys.executable, "-m", "coverage", "json", "-o", str(report)], cwd=project, check=True,
                   capture_output=True, text=True,
                   env={"COVERAGE_FILE": str(combined), "PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(project)})

    measured = {Path(path).name: entry for path, entry in json.loads(report.read_text())["files"].items()}
    assert "alpha.py" in measured, "the combined report must carry the module both shards ran"

    refused = run_gate(project, report)
    assert refused.returncode == 1, refused.stdout + refused.stderr
    assert "alpha.py" in refused.stdout and "never ran" in refused.stdout
    # beta.py is added on the branch and nothing imports it: the gate says so rather than scoring it zero.
    assert "beta.py" in refused.stdout and "does not mention" in refused.stdout


def test_a_change_that_covers_what_it_adds_passes(project: Path) -> None:
    (project / "scripts" / "beta.py").unlink()
    git(project, "add", "-A")
    (project / "scripts" / "alpha.py").write_text("def value():\n    return 1\n\ndef added():\n    return 1\n",
                                                  encoding="utf-8")
    git(project, "commit", "-qam", "the covered change")
    data = project / "data"
    data.mkdir()
    # This variant runs the added function too, so the change covers every line it adds.
    (project / "use_alpha.py").write_text(
        "from scripts.alpha import added, value\n\ndef test_both():\n    assert value() == 1 and added() == 1\n",
        encoding="utf-8")
    subprocess.run([sys.executable, "-m", "coverage", "run", "-m", "pytest", "use_alpha.py", "-q",
                    "-p", "no:cacheprovider"], cwd=project, check=True, capture_output=True, text=True,
                   env={"COVERAGE_FILE": str(data / "coverage.1"), "PATH": "/usr/bin:/bin:/usr/local/bin",
                        "HOME": str(project)})
    combined = data / ".coverage"
    subprocess.run([sys.executable, "-m", "coverage", "combine", str(data / "coverage.1")], cwd=project, check=True,
                   capture_output=True, text=True,
                   env={"COVERAGE_FILE": str(combined), "PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(project)})
    report = project / "coverage.json"
    subprocess.run([sys.executable, "-m", "coverage", "json", "-o", str(report)], cwd=project, check=True,
                   capture_output=True, text=True,
                   env={"COVERAGE_FILE": str(combined), "PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(project)})
    accepted = run_gate(project, report)
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr


def test_the_workflow_names_the_data_file_where_the_uploader_will_carry_it() -> None:
    """The dot-file that the uploader dropped is now a test failure rather than a failed job."""
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = workflow["jobs"]["backend-tests"]["steps"]
    env = next(step["env"] for step in steps if step.get("name") == "Run this shard")
    name = Path(env["COVERAGE_FILE"]).name
    assert not name.startswith("."), name
    uploaded = next(step for step in steps if "upload-artifact" in str(step.get("uses", "")))
    assert any("coverage." in str(path) for path in uploaded["with"]["path"].splitlines())
