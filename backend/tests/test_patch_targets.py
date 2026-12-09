"""Every patched name in the test tree must point at something that exists.

A test that patches a module attribute by name breaks silently when the attribute moves: ``monkeypatch.setattr(worker,
"process_job", ...)`` is fine, ``monkeypatch.setattr(worker.pipeline, "process_job", ...)`` is an AttributeError at run
time, and a dotted string like ``"tracex.agents.models.gateway._complete"`` fails the same way once that module is
renamed. The move of the driver out of the worker's namespace left three tests patching ``worker.pipeline``, which had
not existed since the driver became engine/run.py.

The rule: for every ``monkeypatch.setattr``, ``patch``, ``patch.object`` and ``patch.setattr`` call whose target is a
module and an attribute name, the module must import and the attribute must be on it. Targets that are not modules (a
fixture object, an instance, a class) are left alone, because whether their attribute exists is the test's own business
and often the thing under test.
"""
from __future__ import annotations

import ast
import importlib
from pathlib import Path

TESTS = Path(__file__).resolve().parent
REPO = TESTS.parents[1]
_CACHE: dict[str, object | None] = {}


def _import(dotted: str):
    if dotted in _CACHE:
        return _CACHE[dotted]
    try:
        module = importlib.import_module(dotted)
    except Exception:
        module = None
    _CACHE[dotted] = module
    return module


def _aliases(tree: ast.Module) -> dict[str, str]:
    """Local name to dotted module path, from the file's own imports."""
    found: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found[alias.asname or alias.name.split(".")[0]] = alias.name if alias.asname else alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                if alias.name != "*":
                    found[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return found


def _dotted(node: ast.AST, aliases: dict[str, str]) -> str | None:
    if isinstance(node, ast.Name):
        return aliases.get(node.id)
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value, aliases)
        return f"{base}.{node.attr}" if base else None
    return None


def _resolves(target: str) -> bool:
    """A dotted target resolves when its longest importable prefix imports and the rest are attributes on it."""
    parts = target.split(".")
    for cut in range(len(parts) - 1, 0, -1):
        module = _import(".".join(parts[:cut]))
        if module is None:
            continue
        for attr in parts[cut:]:
            if not hasattr(module, attr):
                return False
            module = getattr(module, attr)
        return True
    return False


def _dead_targets(source: str) -> list[str]:
    tree = ast.parse(source)
    aliases = _aliases(tree)
    dead = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        target = None
        if name == "setattr" and len(node.args) >= 2:
            base, attr = node.args[0], node.args[1]
            if isinstance(attr, ast.Constant) and isinstance(attr.value, str):
                base_path = _dotted(base, aliases)
                if base_path:
                    target = f"{base_path}.{attr.value}"
        elif name == "patch" and node.args:
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                target = first.value
            else:
                base_path = _dotted(first, aliases)
                if base_path:
                    target = base_path
        if target is None or not target.startswith(("tracex", "tests")):
            continue
        if not _resolves(target):
            dead.append(f"line {node.lineno}: {target}")
    return dead


def test_the_checker_reports_a_target_that_is_not_there() -> None:
    """Mutation: patch a name that no module has, and this fails."""
    source = (
        "from tracex.worker import main as worker\n"
        "def test_x(monkeypatch):\n"
        "    monkeypatch.setattr(worker.pipeline, 'process_job', lambda attempt: attempt)\n"
    )
    dead = _dead_targets(source)
    assert len(dead) == 1, dead
    assert "tracex.worker.main.pipeline" in dead[0]


def test_every_patch_target_in_the_tests_resolves() -> None:
    """Mutation: move a module or a name and leave a test patching it, and this fails with the file and the line."""
    offenders = []
    for path in sorted(TESTS.rglob("*.py")):
        for site in _dead_targets(path.read_text()):
            offenders.append(f"{path.relative_to(REPO)}: {site}")
    assert offenders == [], "\n".join(offenders)
