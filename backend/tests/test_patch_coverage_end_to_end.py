"""The patch-coverage gate, end to end: real coverage files, real combine, real diff, real script.

Three times the gate failed on this repository for a reason no unit test could see: a data file the artifact uploader
skipped because its name began with a dot, a coverage report that named a file by its absolute path while the diff named
it relative to the repository, and a diff that named files no shard measures at all. All three are properties of the
transport between four processes, and the unit tests hand `report()` dictionaries, so none of them could fail there.

This runs the transport. Two coverage processes write the two files the workflow's shards write, `coverage combine` joins
them by name, `coverage json` writes the report, a temporary git repository provides a real diff, and the script runs as
a subprocess exactly as the job runs it. The temporary repository has the shape of this one: the measured package under
`backend/src`, the coverage configuration in `backend/pyproject.toml` naming what is measured, and a CI script outside it.

A change to any link - the file name, the upload filter, the path form, the diff mapping, the roots read from the
configuration - fails here in seconds.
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

#: The package the temporary repository measures, and the roots its configuration names.
PACKAGE = "tracex"
CONFIG = """[tool.coverage.run]
source = ["src/tracex"]
"""


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def coverage_data(cwd: Path, data_file: Path, module: str, lines: int) -> None:
    """One coverage run in the shape a shard produces: a data file at an explicit path."""
    (cwd / f"use_{module}.py").write_text(
        f"from {PACKAGE}.{module} import value\n\ndef test_value():\n    assert value() == {lines}\n",
        encoding="utf-8")
    subprocess.run([sys.executable, "-m", "coverage", "run", "-m", "pytest", f"use_{module}.py", "-q",
                    "-p", "no:cacheprovider"], cwd=cwd, check=True, capture_output=True, text=True,
                   env={"COVERAGE_FILE": str(data_file), "PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(cwd),
                        "PYTHONPATH": str(cwd / "backend" / "src")})


def combine(cwd: Path, *data_files: Path) -> Path:
    """The two steps the coverage job runs: combine the shards by name, then write the report."""
    combined = cwd / "data" / ".coverage"
    subprocess.run([sys.executable, "-m", "coverage", "combine", *map(str, data_files)], cwd=cwd, check=True,
                   capture_output=True, text=True,
                   env={"COVERAGE_FILE": str(combined), "PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(cwd)})
    report = cwd / "coverage.json"
    subprocess.run([sys.executable, "-m", "coverage", "json", "-o", str(report)], cwd=cwd, check=True,
                   capture_output=True, text=True,
                   env={"COVERAGE_FILE": str(combined), "PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(cwd)})
    return report


def _base(root: Path) -> None:
    (root / "backend" / "src" / PACKAGE).mkdir(parents=True)
    (root / "backend" / "pyproject.toml").write_text(CONFIG, encoding="utf-8")
    (root / "backend" / "src" / PACKAGE / "__init__.py").write_text("", encoding="utf-8")
    (root / "backend" / "src" / PACKAGE / "alpha.py").write_text("def value():\n    return 1\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-qm", "base")


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    """A repository shaped like this one, with one module changed and one added on the branch."""
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "user.email", "test@example.invalid")
    git(root, "config", "user.name", "test")
    _base(root)
    # The change under test: one covered line, one that no test runs, a module nothing imports, and a CI script.
    alpha = root / "backend" / "src" / PACKAGE / "alpha.py"
    alpha.write_text("def value():\n    return 1\n\ndef added():\n    return 2\n", encoding="utf-8")
    (root / "backend" / "src" / PACKAGE / "beta.py").write_text("def value():\n    return 3\n", encoding="utf-8")
    (root / "scripts").mkdir()
    (root / "scripts" / "ci_tool.py").write_text("print('a CI tool no shard measures')\n", encoding="utf-8")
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
    report = combine(project, data / "coverage.1", data / "coverage.2")

    measured = {Path(path).name: entry for path, entry in json.loads(report.read_text())["files"].items()}
    assert "alpha.py" in measured, "the combined report must carry the module both shards ran"

    refused = run_gate(project, report)
    assert refused.returncode == 1, refused.stdout + refused.stderr
    assert "alpha.py" in refused.stdout and "never ran" in refused.stdout
    # beta.py is added inside the measured roots and nothing imports it: the gate says so rather than scoring it zero.
    assert "beta.py" in refused.stdout and "does not mention" in refused.stdout


def test_a_file_outside_the_measured_roots_is_a_notice_and_not_a_failure(project: Path) -> None:
    """scripts/ci_tool.py is in the diff and in no coverage report, because no shard measures that tree.

    This is the half that used to fail the job: a shell script or a CI tool cannot appear in a Python coverage report,
    and calling it uncovered is the gate inventing a requirement. The roots come from the coverage configuration, so a
    gate that stopped reading them and fell back to its own list would fail this test on that file.
    """
    data = project / "data"
    data.mkdir()
    coverage_data(project, data / "coverage.1", "alpha", 1)
    report = combine(project, data / "coverage.1")
    gate = run_gate(project, report)
    assert "ci_tool.py" in gate.stdout and "not measured" in gate.stdout, gate.stdout
    assert not any("::error" in line and "ci_tool.py" in line for line in gate.stdout.splitlines()), gate.stdout


def test_a_file_inside_the_roots_but_missing_from_the_report_still_fails(project: Path) -> None:
    """The other half, pinned on its own: inside the measured roots and absent from the report is a failure.

    This is the case that cost three rounds - the report named the file absolutely while the diff named it relatively,
    and a gate that shrugged at a missing file scored it as nothing rather than as a problem.
    """
    # Amend rather than commit again: the diff the gate reads is base..HEAD, so the added files stay in it.
    (project / "scripts" / "ci_tool.py").unlink()
    git(project, "add", "-A")
    git(project, "commit", "-q", "--amend", "--no-edit")
    data = project / "data"
    data.mkdir()
    coverage_data(project, data / "coverage.1", "alpha", 1)
    report = combine(project, data / "coverage.1")
    gate = run_gate(project, report)
    assert gate.returncode == 1, gate.stdout + gate.stderr
    assert "beta.py" in gate.stdout and "does not mention" in gate.stdout, gate.stdout


def test_a_change_that_covers_what_it_adds_passes(project: Path) -> None:
    (project / "backend" / "src" / PACKAGE / "beta.py").unlink()
    (project / "scripts" / "ci_tool.py").unlink()
    (project / "backend" / "src" / PACKAGE / "alpha.py").write_text(
        "def value():\n    return 1\n\ndef added():\n    return 1\n", encoding="utf-8")
    git(project, "add", "-A")
    git(project, "commit", "-q", "--amend", "--no-edit")
    data = project / "data"
    data.mkdir()
    # This variant runs the added function too, so the change covers every line it adds.
    (project / "use_alpha.py").write_text(
        f"from {PACKAGE}.alpha import added, value\n\ndef test_both():\n    assert value() == 1 and added() == 1\n",
        encoding="utf-8")
    subprocess.run([sys.executable, "-m", "coverage", "run", "-m", "pytest", "use_alpha.py", "-q",
                    "-p", "no:cacheprovider"], cwd=project, check=True, capture_output=True, text=True,
                   env={"COVERAGE_FILE": str(data / "coverage.1"), "PATH": "/usr/bin:/bin:/usr/local/bin",
                        "HOME": str(project), "PYTHONPATH": str(project / "backend" / "src")})
    report = combine(project, data / "coverage.1")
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
