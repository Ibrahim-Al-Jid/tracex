"""The sandbox binds for a reviewed tool are derived from its entry module's imports, never listed by hand.

A tool's code is its own: the entry module and every module it imports from the same folder have to be readable inside the
sandbox. Listing them by hand made each new predicate module a config edit waiting to be forgotten, and a missing bind is
not a wrong finding: the tool dies at import and the run is reported as a tool failure. These cases pin the derivation, and
they fail the way the defect failed: a module nothing names, and a sandbox that only holds the files the record derived.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

from tracex.core.limits import repo_root
from tracex.deterministic.catalog import derived_ro_binds, load_registry

#: A predicate module that no tool record mentions: it exists only to be imported.
LATER_PREDICATE = '''"""A predicate added after the tool record was written."""
from __future__ import annotations

import ast


def call_lines(tree: ast.Module) -> list[int]:
    return [node.lineno for node in ast.walk(tree) if isinstance(node, ast.Call)]
'''


def _tree(tmp_path: Path) -> Path:
    """A copy of the repository parts a tool needs: its record, the records it is validated against, and its code."""
    root = tmp_path / "repo"
    (root / "catalog").mkdir(parents=True)
    shutil.copytree(repo_root() / "catalog" / "tools", root / "catalog" / "tools")
    shutil.copytree(repo_root() / "catalog" / "weaknesses", root / "catalog" / "weaknesses")
    shutil.copytree(repo_root() / "sandbox" / "checks", root / "sandbox" / "checks")
    return root


def _record(root: Path) -> dict:  # type: ignore[type-arg]
    return json.loads((root / "catalog" / "tools" / "flow-checks.json").read_text(encoding="utf-8"))


def test_a_module_added_after_the_record_is_bound_without_touching_the_record(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    (root / "sandbox" / "checks" / "later_predicate.py").write_text(LATER_PREDICATE, encoding="utf-8")
    entry = root / "sandbox" / "checks" / "flow_checks.py"
    entry.write_text("import later_predicate\n" + entry.read_text(encoding="utf-8"), encoding="utf-8")

    record = _record(root)
    assert "extra_ro_binds" not in record, "the binds are derived, so the record must not carry a list"
    binds = derived_ro_binds(root, record["derive_ro_binds"], [])

    assert ["sandbox/checks/later_predicate.py", "/work/checks/later_predicate.py"] in binds
    assert ["sandbox/checks/flow_checks.py", "/work/checks/flow_checks.py"] in binds


def test_the_derived_binds_are_every_module_the_entry_module_imports_from_its_folder(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    record = _record(root)
    errors: list[str] = []
    binds = derived_ro_binds(root, record["derive_ro_binds"], errors)
    assert errors == []
    bound = {Path(inside).name for _host, inside in binds}
    imported = set()
    for module in root.joinpath("sandbox", "checks").glob("*.py"):
        text = module.read_text(encoding="utf-8")
        for other in root.joinpath("sandbox", "checks").glob("*.py"):
            if other is module:
                continue
            if f"import {other.stem}\n" in text or f"from {other.stem} import" in text:
                imported.add(other.name)
                imported.add(module.name)
    assert imported <= bound, f"a module is imported but not bound: {sorted(imported - bound)}"


def test_a_sandbox_holding_only_the_derived_binds_loads_and_runs_the_tool(tmp_path: Path) -> None:
    """The failure this replaces: with one module left out, the tool exits non-zero and the run is a tool failure."""
    root = _tree(tmp_path)
    record = _record(root)
    binds = derived_ro_binds(root, record["derive_ro_binds"], [])
    checks = tmp_path / "work" / "checks"
    checks.mkdir(parents=True)
    for host, inside in binds:
        shutil.copy2(root / host, checks / Path(inside).name)
    source = tmp_path / "src"
    source.mkdir()
    (source / "main.py").write_text("print(1)\n", encoding="utf-8")
    output = tmp_path / "out"
    output.mkdir()
    report = output / "flow-checks.json"

    done = subprocess.run(  # noqa: S603 - the interpreter and the script are both this repository's
        [sys.executable, str(checks / "flow_checks.py"), str(source), str(report)],
        capture_output=True, text=True, timeout=120, check=False)

    assert done.returncode == 0, done.stderr
    assert json.loads(report.read_text(encoding="utf-8"))["scanned"] == ["main.py"]


def test_the_runner_and_the_registry_derive_the_same_binds() -> None:
    """Two derivations, one answer: the engine's for the cache and coverage, the runner's for the mounts.

    The runner is the process that actually mounts the binds, and it loads the tool record itself rather than the
    registry, so its derivation has to agree with the engine's. That disagreement is what made the first version of this
    fix look green in unit tests and fail the end-to-end case: the engine derived the binds and the sandbox got none.
    """
    import importlib.util

    path = repo_root() / "sandbox" / "runner" / "runner.py"
    spec = importlib.util.spec_from_file_location("tracex_sandbox_runner", path)
    assert spec and spec.loader
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)

    tool = load_registry().tools["flow-checks"]
    assert runner.derived_binds(repo_root(), tool["derive_ro_binds"]) == tool["extra_ro_binds"]


def test_the_shipped_record_derives_its_binds_from_its_own_entry_module() -> None:
    tool = load_registry().tools["flow-checks"]
    assert tool["derive_ro_binds"] == "sandbox/checks/flow_checks.py"
    bound = {Path(inside).name for _host, inside in tool["extra_ro_binds"]}
    assert "flow_checks.py" in bound
    for host, inside in tool["extra_ro_binds"]:
        assert (repo_root() / host).is_file(), f"bound file is not there: {host}"
        assert inside.startswith("/work/checks/")
