"""The Python checks in TOOL-003: five ic.pypi checks mirroring the five npm ones (WK-018, WK-020 to WK-023).

The check functions are tested directly: they are standard-library Python that runs inside the sandbox, reads files and
executes nothing from the scanned source. The end-to-end case runs the real tool entry point over a small tree and reads
the report it writes, so a check that stops being wired to a file type fails here.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from tracex.core.limits import repo_root
from tracex.deterministic.catalog import load_registry

REPO = repo_root()
spec = importlib.util.spec_from_file_location("internal_checks_pypi", REPO / "sandbox/checks/internal_checks.py")
ic = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
spec.loader.exec_module(ic)  # type: ignore[union-attr]


def ids(found: list[dict]) -> list[str]:
    return [f["check_id"] for f in found]


# --- requirements files

@pytest.mark.parametrize("line", ["flask", "flask[async]", "requests ; python_version < '3.12'", "django "])
def test_a_requirement_with_no_version_specifier_is_unpinned(line: str) -> None:
    found = ic.check_requirements("requirements.txt", line + "\n")
    assert ids(found) == ["ic.pypi.unpinned-dependency-range"], found
    assert found[0]["start"] == found[0]["end"] == 1


@pytest.mark.parametrize("line", ["flask==2.0.1", "flask>=2", "flask~=2.0", "flask!=2.0.1", "flask==2.*"])
def test_a_pinned_or_ranged_requirement_is_not_flagged_as_unpinned(line: str) -> None:
    assert "ic.pypi.unpinned-dependency-range" not in ids(ic.check_requirements("requirements.txt", line + "\n"))


@pytest.mark.parametrize("line", [
    "git+https://github.com/a/b.git#egg=b",
    "https://example.com/b-1.0.tar.gz",
    "file:../b",
    "./vendor/b",
    "/opt/b",
    "b @ https://example.com/b-1.0.tar.gz",
    "-e .",
    "--editable=../b",
])
def test_a_requirement_from_a_non_registry_source_is_flagged(line: str) -> None:
    assert "ic.pypi.non-registry-dependency" in ids(ic.check_requirements("requirements.txt", line + "\n"))


@pytest.mark.parametrize("line", [
    "--index-url http://pypi.example.com/simple",
    "-i http://pypi.example.com/simple",
    "--extra-index-url http://mirror.example.com",
    "--trusted-host pypi.example.com",
])
def test_an_http_index_or_a_trusted_host_in_a_requirements_file_is_flagged(line: str) -> None:
    assert "ic.pypi.insecure-index-url" in ids(ic.check_requirements("requirements.txt", line + "\n"))


def test_comments_and_blank_lines_are_not_requirements() -> None:
    assert ic.check_requirements("requirements.txt", "# flask\n\n   \nflask==2.0.1\n") == []


def test_the_line_number_is_the_line_the_requirement_is_on() -> None:
    found = ic.check_requirements("requirements.txt", "flask==2.0.1\nrequests\n")
    assert [(f["check_id"], f["start"]) for f in found] == [("ic.pypi.unpinned-dependency-range", 2)]


# --- pip configuration

def test_a_pip_config_that_points_at_http_is_flagged() -> None:
    found = ic.check_pip_config("pip.conf", "[global]\nindex-url = http://pypi.example.com/simple\n")
    assert [(f["check_id"], f["start"]) for f in found] == [("ic.pypi.insecure-index-url", 2)]


def test_a_pip_config_over_https_is_not_flagged() -> None:
    assert ic.check_pip_config("pip.conf", "[global]\nindex-url = https://pypi.org/simple\n") == []


# --- setup.py and pyproject.toml

def test_a_cmdclass_hook_in_setup_py_is_flagged() -> None:
    found = ic.check_setup_py("setup.py", "from setuptools import setup\nsetup(name='x', cmdclass={'install': C})\n")
    assert [(f["check_id"], f["start"]) for f in found] == [("ic.pypi.install-hook", 2)]


def test_pyproject_dependencies_are_read_with_their_line() -> None:
    text = '[project]\nname = "x"\ndependencies = [\n  "flask",\n  "requests==2.31.0",\n]\n'
    found, parsed = ic.check_pyproject("pyproject.toml", text)
    assert parsed
    assert [(f["check_id"], f["start"]) for f in found] == [("ic.pypi.unpinned-dependency-range", 4)]


def test_a_pyproject_cmdclass_table_is_an_install_hook() -> None:
    text = '[tool.setuptools.cmdclass]\ninstall = "build:Install"\n'
    found, parsed = ic.check_pyproject("pyproject.toml", text)
    assert parsed and ids(found) == ["ic.pypi.install-hook"], found


def test_a_pyproject_that_is_not_toml_is_reported_as_not_parsed() -> None:
    found, parsed = ic.check_pyproject("pyproject.toml", "[project\nname = ")
    assert (found, parsed) == ([], False)


# --- lockfiles

@pytest.mark.parametrize("line,hit", [
    ('url = "http://files.example.com/a-1.0.tar.gz"', True),
    ('"resolved": "git://github.com/a/b.git#abc"', True),
    ('url = "https://files.pythonhosted.org/a-1.0.tar.gz"', False),
    ('url = "git+https://github.com/a/b.git"', False),
])
def test_a_lockfile_resolving_an_artifact_without_tls(line: str, hit: bool) -> None:
    assert bool(ic.PYPI_INSECURE_SOURCE.search(line)) is hit


# --- the tool, end to end

def test_the_tool_reads_every_python_file_type_and_reports_what_it_scanned(tmp_path: Path) -> None:
    src = tmp_path / "src"
    (src / "service").mkdir(parents=True)
    (src / "service/requirements.txt").write_text("flask\ngit+https://github.com/a/b.git\n")
    (src / "service/pip.conf").write_text("[global]\ntrusted-host = pypi.example.com\n")
    (src / "service/pyproject.toml").write_text('[project]\ndependencies = ["requests"]\n')
    (src / "service/setup.py").write_text("setup(cmdclass={'install': C})\n")
    (src / "service/poetry.lock").write_text('url = "http://files.example.com/a.tar.gz"\n')
    out = tmp_path / "out.json"
    assert ic.main(src, out) == 0
    report = json.loads(out.read_text())
    assert sorted(report["scanned"]) == [
        "service/pip.conf", "service/poetry.lock", "service/pyproject.toml", "service/requirements.txt", "service/setup.py"]
    assert sorted(ids(report["results"])) == [
        "ic.pypi.insecure-index-url", "ic.pypi.insecure-lockfile-source", "ic.pypi.install-hook",
        "ic.pypi.non-registry-dependency", "ic.pypi.unpinned-dependency-range", "ic.pypi.unpinned-dependency-range"]


def test_a_virtualenv_or_a_build_directory_is_not_read(tmp_path: Path) -> None:
    src = tmp_path / "src"
    (src / ".venv/lib").mkdir(parents=True)
    (src / ".venv/lib/requirements.txt").write_text("flask\n")
    out = tmp_path / "out.json"
    assert ic.main(src, out) == 0
    assert json.loads(out.read_text())["results"] == []


def test_the_registry_declares_the_python_checks_consistently() -> None:
    reg = load_registry()
    assert not reg.errors
    # The state is named per capability, because a promotion moves one and not the others. Four of these five were
    # promoted by the 26 December 2026 scan; CAP-WK-023-pypi-non-registry-dependency is held, because its positive tree
    # does not finish scanning (docs/records/live-runs/2026-12-26-phase3-promotion-scans.md).
    for wk, cap, rule, state in [
            ("WK-018", "CAP-WK-018-pypi-insecure-lockfile-source", "ic.pypi.insecure-lockfile-source", "supported"),
            ("WK-020", "CAP-WK-020-pypi-insecure-index-url", "ic.pypi.insecure-index-url", "supported"),
            ("WK-021", "CAP-WK-021-pypi-install-hook", "ic.pypi.install-hook", "supported"),
            ("WK-022", "CAP-WK-022-pypi-unpinned-range", "ic.pypi.unpinned-dependency-range", "supported"),
            ("WK-023", "CAP-WK-023-pypi-non-registry-dependency", "ic.pypi.non-registry-dependency", "implemented")]:
        assert cap in reg.weaknesses[wk]["capability_refs"] and rule in reg.weaknesses[wk]["rule_refs"]
        record = reg.capabilities[cap]
        assert record["tool_id"] == "internal-checks" and record["tool_version"] == "3"
        assert record["support_state"] == state
        assert reg.tools["internal-checks"]["builtin_rules"][rule] == wk
    assert reg.tools["internal-checks"]["version"] == "3"
