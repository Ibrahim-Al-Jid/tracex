"""The BE-04.01 matrix file, held to the tree: generated, complete, and every reference in it a real test.

The file is evidence, so the two ways evidence goes bad are the two things checked here. It can drift from the policy
table and the tests that drive it, which ``test_the_matrix_file_is_current`` catches by regenerating it. And it can
name a test that does not exist or has been renamed, which ``test_every_reference_resolves`` catches by parsing each
reference and looking for the function in the module it names.
"""

from __future__ import annotations

import ast
import importlib.util
import re
from pathlib import Path

from tracex.security.authz_matrix import POLICY

BACKEND = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "export_endpoint_matrix", BACKEND / "scripts" / "export_endpoint_matrix.py")
export = importlib.util.module_from_spec(SPEC)  # type: ignore[arg-type]
SPEC.loader.exec_module(export)  # type: ignore[union-attr]

#: ``KEY[GET /v1/projects]`` in a cell, a bare ``KEY`` where a row names a test of its own, and
#: ``tests/test_x.py::test_name`` anywhere.
CELL = re.compile(r"`([A-Z][A-Z0-9_]*)(?:\[([^\]]*)\])?`")
FULL = re.compile(r"`(tests/[A-Za-z0-9_/]+\.py)(?:::([A-Za-z0-9_]+))?`")
ROUTE_ROW = re.compile(r"^\| (GET|POST|PUT|PATCH|DELETE) \| `(/[^`]+)` \|")


def _document() -> str:
    assert export.DOC.exists(), f"{export.DOC} is missing: run python backend/scripts/export_endpoint_matrix.py"
    return export.DOC.read_text(encoding="utf-8")


def _functions(relative: str) -> set[str]:
    source = BACKEND / relative
    assert source.exists(), f"{relative} is named in the matrix but is not in the tree"
    return {node.name for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)}


def test_the_matrix_file_is_current() -> None:
    assert _document() == export.render(), (
        "the matrix is out of date: run python backend/scripts/export_endpoint_matrix.py")


def test_every_route_has_exactly_one_row() -> None:
    rows = [m.group(0) for m in (ROUTE_ROW.match(line) for line in _document().splitlines()) if m]
    listed = [(m.group(1), m.group(2)) for m in (ROUTE_ROW.match(line) for line in _document().splitlines()) if m]
    assert len(rows) == len(POLICY), f"{len(rows)} route rows for {len(POLICY)} routes"
    assert sorted(listed) == sorted((p.method, p.path) for p in POLICY)


def _route_of(parameter: str) -> tuple[str, str] | None:
    """``GET /v1/projects`` and ``GET /v1/projects-expired`` both name the route ``GET /v1/projects``."""
    text = parameter
    for suffix in ("-expired", "-revoked"):
        if text.endswith(suffix):
            text = text[: -len(suffix)]
    method, _, path = text.partition(" ")
    return (method, path) if method and path else None


def test_every_reference_resolves() -> None:
    """A cell's key is in the legend, the legend's test exists, and a parametrised cell names a real route."""
    document = _document()
    routes = {(p.method, p.path) for p in POLICY}
    problems: list[str] = []
    for key, parameter in CELL.findall(document):
        if not parameter and key not in export.LEGEND:
            continue  # an ordinary code span, not a reference
        reference = export.LEGEND.get(key)
        if reference is None:
            problems.append(f"{key} is not in the legend")
            continue
        module, _, function = reference.partition("::")
        if function not in _functions(module):
            problems.append(f"{key} names {reference}, which is not defined in {module}")
            continue
        if parameter and _route_of(parameter) not in routes:
            problems.append(f"{key}[{parameter}] names no route in the policy table")
    assert not problems, "\n".join(problems)


def test_every_full_reference_resolves() -> None:
    """Every `tests/...` path in the file is a module that exists, and its function is defined when it names one."""
    problems: list[str] = []
    for module, function in FULL.findall(_document()):
        if not (BACKEND / module).exists():
            problems.append(f"{module} is named in the matrix but is not in the tree")
            continue
        if function and function not in _functions(module):
            problems.append(f"{module}::{function} is named in the matrix but is not defined there")
    assert not problems, "\n".join(problems)


def test_the_legend_covers_every_key_a_cell_uses() -> None:
    used = {key for key, _ in CELL.findall(_document())}
    assert used <= set(export.LEGEND), f"unresolved keys: {sorted(used - set(export.LEGEND))}"
    assert set(export.LEGEND) <= used, f"legend keys nothing names: {sorted(set(export.LEGEND) - used)}"
