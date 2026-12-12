"""The suite's own settings: one configuration file, and the three settings that make it hold.

The repository root used to carry a second pytest.ini that declared the markers and nothing else. pytest reads the first
configuration file it finds above its arguments, so running the suite from the root dropped the timeout and the warnings
filter without saying so, and running it from backend/ did not. Each test here runs pytest against this file rather than
reading it, so a setting that is declared but not in force fails.
"""

from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent


def settings() -> dict[str, object]:
    return tomllib.loads((BACKEND / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["pytest"]["ini_options"]


def run_pytest(tmp_path: Path, source: str, *args: str) -> subprocess.CompletedProcess[str]:
    """Run pytest on a generated file with this repository's configuration and nothing else."""
    case = tmp_path / "test_generated.py"
    case.write_text(source, encoding="utf-8")
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(case), "-q", "-p", "no:cacheprovider",
         "-c", str(BACKEND / "pyproject.toml"), "--rootdir", str(tmp_path), *args],
        capture_output=True, text=True, check=False, cwd=str(tmp_path))


def test_the_suite_has_one_configuration_file_and_it_is_the_backend_one() -> None:
    assert (BACKEND / "pyproject.toml").exists()
    for name in ("pytest.ini", "tox.ini", "setup.cfg"):
        assert not (REPO / name).exists(), f"{name} at the root would take over when pytest runs from the root"


def test_a_warning_fails_the_test_that_raised_it(tmp_path: Path) -> None:
    run = run_pytest(tmp_path, "import warnings\n\ndef test_warns():\n    warnings.warn('a deprecation nobody noticed', UserWarning)\n")
    assert run.returncode != 0, run.stdout
    assert "UserWarning" in run.stdout


def test_a_marker_nobody_registered_is_refused(tmp_path: Path) -> None:
    run = run_pytest(tmp_path, "import pytest\n\n@pytest.mark.not_a_real_marker\ndef test_marked():\n    pass\n")
    assert run.returncode != 0, run.stdout
    assert "not_a_real_marker" in run.stdout


def test_the_per_test_timeout_is_declared_and_enforced(tmp_path: Path) -> None:
    assert settings()["timeout"] == 120
    # The declared limit is two minutes, which no test may spend here: the same key lowered to one second proves the
    # plugin is installed and that the key this file declares is the one it reads.
    run = run_pytest(tmp_path, "import time\n\ndef test_sleeps():\n    time.sleep(3)\n", "-o", "timeout=1")
    assert run.returncode != 0, run.stdout
    assert "Timeout" in run.stdout
