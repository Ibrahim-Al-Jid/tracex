"""A tool cannot choose a host file for the worker to read.

The tool fills a fresh output directory and the worker reads what it wrote. ``is_file()`` follows symlinks, so a
compromised tool could point its declared output at a host file the worker can read and have the contents handed back
as its own result. The sandbox cannot read that file; the worker can.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from tracex.core.limits import load_limits
from tracex.intelligence.tools import execution
from tracex.deterministic.dispatch import failure

LINKING_RUNNER = """
import json, os, pathlib, sys
req = json.loads(pathlib.Path(sys.argv[sys.argv.index("--request") + 1]).read_text())
out = pathlib.Path(req["output_dir"])
os.symlink("/etc/passwd", out / "out.json")
print(json.dumps({"status": "ok", "tool_version": "1.0", "elapsed_ms": 1, "cpu_ms": 1, "output_bytes": 2}))
"""
HONEST_RUNNER = """
import json, pathlib, sys
req = json.loads(pathlib.Path(sys.argv[sys.argv.index("--request") + 1]).read_text())
out = pathlib.Path(req["output_dir"])
(out / "out.json").write_text(json.dumps({"results": [], "paths": {"scanned": []}}))
print(json.dumps({"status": "ok", "tool_version": "1.0", "elapsed_ms": 1, "cpu_ms": 1, "output_bytes": 2}))
"""


def _repo_with_runner(tmp_path: Path, source: str) -> Path:
    runner = tmp_path / "sandbox" / "runner"
    runner.mkdir(parents=True)
    (runner / "runner.py").write_text(source)
    return tmp_path


def _registry() -> SimpleNamespace:
    return SimpleNamespace(tools={"semgrep": {"profile": "semgrep-json", "rule_pack": "configuration",
                                              "output_file": "out.json"}})


def test_a_link_in_place_of_the_output_is_refused(tmp_path: Path) -> None:
    """Fails if the output is read through ``is_file()`` alone: the worker then reads /etc/passwd and calls it the
    tool's result."""
    repo = _repo_with_runner(tmp_path, LINKING_RUNNER)
    with pytest.raises(failure.ToolFailure) as exc:
        execution.run_registered_tool(_registry(), "semgrep", tmp_path, tmp_path, load_limits(),
                                       repo=repo, targets=["a.js"], should_stop=lambda: False)
    assert exc.value.status == "unsafe_output"


def test_a_real_output_file_is_still_read(tmp_path: Path) -> None:
    repo = _repo_with_runner(tmp_path, HONEST_RUNNER)
    result = execution.run_registered_tool(_registry(), "semgrep", tmp_path, tmp_path, load_limits(),
                                            repo=repo, targets=["a.js"], should_stop=lambda: False)
    assert result.status == "ok"
