"""Every patched name in the test tree must point at something that exists.

A test that patches a module attribute by name breaks silently when the attribute moves: ``monkeypatch.setattr(worker,
"process_job", ...)`` is fine, ``monkeypatch.setattr(worker.pipeline, "process_job", ...)`` is an AttributeError at run
time, and a dotted string like ``"tracex.agents.models.gateway._complete"`` fails the same way once that module is
renamed. The move of the driver out of the worker's namespace left three tests patching ``worker.pipeline``, which had
not existed since the driver became engine/run.py.

The rule, stated as exactly as it can be kept: a target is checked when it names a module this file imports and an
attribute on it, in one of these shapes:

* ``monkeypatch.setattr(module, "name", value)``
* ``patch.object(module, "name")``
* ``patch.setattr(module, "name", value)``
* ``patch("dotted.path.to.name")`` and ``patch.setattr("dotted.path", "name", value)``

The module has to import and the attribute has to be on it. A dotted string resolves through its longest importable
prefix, so ``tracex.agents.models.gateway._complete`` is checked even though ``tracex.agents.models.gateway`` is the last
thing that imports.

What it does not check, and why: a target whose base is not a module imported in that file, which covers a fixture
object, an instance, a class and a ``SimpleNamespace``; and ``patch.dict``, ``delattr`` and ``setitem``, which name a
mapping or delete rather than replace an attribute. Those targets are roughly seventy of the hundred and sixty-one patch
calls in this tree. For them, whether the attribute exists is either the thing the test is checking or is proved by the
test running; this guard is for the case where a module moved and the patch silently pointed at nothing.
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
        if name in {"setattr", "object"} and len(node.args) >= 2:
            base, attr = node.args[0], node.args[1]
            base_is_string = isinstance(base, ast.Constant) and isinstance(base.value, str)
            attr_is_string = isinstance(attr, ast.Constant) and isinstance(attr.value, str)
            if base_is_string and attr_is_string:
                target = f"{base.value}.{attr.value}"          # patch.setattr("module.path", "name", value)
            elif base_is_string and len(node.args) == 2:
                target = base.value                            # patch.setattr("module.path.name", value)
            elif attr_is_string and not base_is_string:
                base_path = _dotted(base, aliases)
                if base_path:
                    target = f"{base_path}.{attr.value}"       # monkeypatch.setattr(module, "name", value)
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


def test_the_checker_reports_a_dead_patch_object_and_string_target() -> None:
    """Mutation: name an attribute no module has, through patch.object or a dotted string, and this fails."""
    source = (
        "from unittest.mock import patch\n"
        "from tracex.worker import main as worker\n"
        "def test_x():\n"
        "    with patch.object(worker, 'no_such_name'):\n"
        "        pass\n"
        "    with patch.setattr('tracex.worker.main', 'also_missing', 1):\n"
        "        pass\n"
    )
    dead = _dead_targets(source)
    assert len(dead) == 2, dead
    assert any("no_such_name" in d for d in dead) and any("also_missing" in d for d in dead)


def test_every_patch_target_in_the_tests_resolves() -> None:
    """Mutation: move a module or a name and leave a test patching it, and this fails with the file and the line."""
    offenders = []
    for path in sorted(TESTS.rglob("*.py")):
        for site in _dead_targets(path.read_text()):
            offenders.append(f"{path.relative_to(REPO)}: {site}")
    assert offenders == [], "\n".join(offenders)
