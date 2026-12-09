"""A local may not take the name of a module the file imports and then read that name as the module.

Renaming a module is the cheap half of a move; the expensive half is every scope that already used the old name for
something of its own. ``execution.py`` becoming ``runner.py`` put a module called ``runner`` next to a helper that keeps its
scratch directory in a local called ``runner``, and the local quietly won: the call site read the directory, not the
module. The same shape appeared twice more in this restructure, once with a local named ``state`` and once with a module
imported as an object.

The rule is: a scope that binds a name by something other than an import, where the file imports a module under that
name, and the same scope also uses that name. Reading an attribute is the usual way a module is used, but passing the
name on is enough to be wrong, so both count. The blind spot left is a local that shares a module's name and is never
used in the scope that binds it; ruff's F401 and F821 cover that shape.
"""
from __future__ import annotations

import ast
import importlib.util
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ROOTS = ("backend/src", "backend/tests", "loadtest")
SCOPE_NODES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef,
               ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def _is_module(fullname: str, cache: dict) -> bool:
    if fullname in cache:
        return cache[fullname]
    package_path = REPO / "backend" / "src"
    parts = fullname.split(".")
    local = package_path.joinpath(*parts)
    if local.with_suffix(".py").exists() or (local / "__init__.py").exists():
        cache[fullname] = True
        return True
    try:
        found = importlib.util.find_spec(fullname) is not None
    except (ImportError, ValueError, ModuleNotFoundError):
        found = False
    cache[fullname] = found
    return found


class _Scope:
    def __init__(self, node: ast.AST, label: str) -> None:
        self.node, self.label = node, label
        self.imports: dict[str, tuple[int, str]] = {}
        self.bound: dict[str, int] = {}
        self.uses: dict[str, int] = {}
        self.children: list[_Scope] = []
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            args = node.args
            for arg in args.posonlyargs + args.args + args.kwonlyargs:
                self.bound.setdefault(arg.arg, arg.lineno)
            for arg in (args.vararg, args.kwarg):
                if arg is not None:
                    self.bound.setdefault(arg.arg, arg.lineno)


def _record(node: ast.AST, scope: _Scope) -> None:
    if isinstance(node, ast.Name):
        if isinstance(node.ctx, ast.Store):
            scope.bound.setdefault(node.id, node.lineno)
        else:
            scope.uses.setdefault(node.id, node.lineno)
    elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        scope.uses.setdefault(node.value.id, node.lineno)
    elif isinstance(node, ast.Import):
        for alias in node.names:
            scope.imports.setdefault(alias.asname or alias.name.split(".")[0], (node.lineno, alias.name))
    elif isinstance(node, ast.ImportFrom) and node.module:
        for alias in node.names:
            if alias.name != "*":
                scope.imports.setdefault(alias.asname or alias.name, (node.lineno, f"{node.module}.{alias.name}"))
    elif isinstance(node, ast.ExceptHandler) and node.name:
        scope.bound.setdefault(node.name, node.lineno)


def _walk(node: ast.AST, scope: _Scope) -> None:
    for child in ast.iter_child_nodes(node):
        if isinstance(child, SCOPE_NODES):
            label = getattr(child, "name", "<lambda>" if isinstance(child, ast.Lambda) else "<comprehension>")
            inner = _Scope(child, label)
            scope.children.append(inner)
            _walk(child, inner)
        else:
            _record(child, scope)
            _walk(child, scope)


def _shadow_sites(source: str, cache: dict | None = None) -> list[str]:
    """Every place in ``source`` where a scope binds a name that is not an import and then uses it, while the file
    imports a module of that name."""
    cache = {} if cache is None else cache
    tree = ast.parse(source)
    module = _Scope(tree, "<module>")
    _walk(tree, module)
    scopes: list[_Scope] = []
    pending = [module]
    while pending:
        scope = pending.pop()
        scopes.append(scope)
        pending.extend(scope.children)
    modules: dict[str, str] = {}
    for scope in scopes:
        for name, (_line, fullname) in scope.imports.items():
            if _is_module(fullname, cache):
                modules.setdefault(name, fullname)
    sites = []
    for scope in scopes:
        for name, line in sorted(scope.bound.items()):
            if name in modules and name in scope.uses:
                sites.append(f"line {line} in {scope.label}() binds {name!r} and uses it at line "
                             f"{scope.uses[name]}; the file imports the module {modules[name]} as that name")
    return sites


def test_the_detector_reports_a_local_that_hides_the_module_it_reads() -> None:
    """The detector has to catch the shape this test exists for, or a green run means nothing."""
    source = (
        "import json\n"
        "\n"
        "\n"
        "def helper(value):\n"
        "    json = {'a': 1}\n"
        "    return json.dumps(value)\n"
    )
    sites = _shadow_sites(source)
    assert len(sites) == 1, sites
    assert "binds 'json'" in sites[0]


def test_the_detector_reports_a_local_that_hides_the_module_and_is_only_passed_on() -> None:
    """Reading an attribute is the common use, not the only one: handing the name on is already the wrong object."""
    source = (
        "import json\n"
        "\n"
        "\n"
        "def helper(value, sink):\n"
        "    json = {'a': 1}\n"
        "    sink.append(json)\n"
    )
    sites = _shadow_sites(source)
    assert len(sites) == 1, sites
    assert "binds 'json'" in sites[0]


def test_no_scope_binds_a_local_named_after_a_module_it_reads() -> None:
    """Mutation: give a local the name of a module the file imports and use it, and this fails."""
    cache: dict = {}
    offenders = []
    for root in ROOTS:
        for path in sorted((REPO / root).rglob("*.py")):
            for site in _shadow_sites(path.read_text(), cache):
                offenders.append(f"{path.relative_to(REPO)}: {site}")
    assert offenders == [], "\n".join(offenders)
