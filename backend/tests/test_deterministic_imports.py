"""The deterministic package imports as a package, not through deferred imports.

A module-level import inside a function is how a cycle gets tolerated instead of broken: the two modules import each other,
one of them hides it, and the import graph stops telling the truth about what depends on what. TX-111 was exactly that -
the licence register read four constants from the catalogue, and the catalogue could only reach the register from inside a
function. The constants moved to ``layout.py``, which imports nothing from the package, and the catalogue imports the
register at the top of the file.

This test holds the result: the package's module-level imports form no cycle, and no module in it defers a sibling import.
"""

from __future__ import annotations

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "tracex" / "deterministic"
PREFIX = "tracex.deterministic."


def _module_name(path: Path) -> str:
    return PREFIX + path.relative_to(PACKAGE).with_suffix("").as_posix().replace("/", ".")


def _imports(tree: ast.Module) -> list[str]:
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith(PREFIX):
            found.append(node.module)
        elif isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names if alias.name.startswith(PREFIX))
    return found


def _module_level_imports(tree: ast.Module) -> list[str]:
    found: list[str] = []
    for node in tree.body:  # only the module body, so a deferred import is not counted as a dependency
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith(PREFIX):
            found.append(node.module)
        elif isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names if alias.name.startswith(PREFIX))
    return found


def _graph() -> dict[str, list[str]]:
    return {
        _module_name(path): _module_level_imports(ast.parse(path.read_text(encoding="utf-8"))) for path in sorted(PACKAGE.rglob("*.py"))
    }


def test_the_package_imports_form_no_cycle() -> None:
    graph = _graph()
    assert len(graph) > 10, "the package's modules were not found, so this test would pass without checking anything"
    state: dict[str, int] = {}

    def visit(name: str, trail: list[str]) -> None:
        if state.get(name) == 1:
            raise AssertionError("import cycle: " + " -> ".join([*trail, name]))
        if state.get(name) == 2:
            return
        state[name] = 1
        for dependency in graph.get(name, []):
            if dependency in graph:
                visit(dependency, [*trail, name])
        state[name] = 2

    for name in graph:
        visit(name, [])


def test_no_module_defers_a_sibling_import() -> None:
    offenders = []
    for path in sorted(PACKAGE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        deferred = set(_imports(tree)) - set(_module_level_imports(tree))
        if deferred:
            offenders.append(f"{path.relative_to(PACKAGE.parents[2]).as_posix()} imports {sorted(deferred)} inside a function")
    assert offenders == [], offenders
