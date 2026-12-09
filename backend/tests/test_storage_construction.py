"""One construction path for the object store: the API, the worker, purge and maintenance all take the same one.

A second place that builds a store is a second place that can pick a backend, and the deployment notes say which one is
wired. This pins that the bootstrap module is the only one in the application that names a concrete store.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "tracex"
#: The one module allowed to name a concrete store: it is the construction path everything else asks for.
ALLOWED = {"bootstrap/storage.py"}
CONCRETE = {"LocalObjectStore", "S3ObjectStore"}


def _constructed(path: Path) -> list[int]:
    lines: list[int] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in CONCRETE:
            lines.append(node.lineno)
    return lines


def test_only_the_bootstrap_module_constructs_a_store() -> None:
    offenders = []
    for path in sorted(SRC.rglob("*.py")):
        relative = path.relative_to(SRC).as_posix()
        if relative in ALLOWED:
            continue
        offenders += [f"{relative}:{line}" for line in _constructed(path)]
    assert offenders == [], f"a second object store construction: {offenders}"


def test_the_bootstrap_module_still_builds_the_local_store() -> None:
    assert _constructed(SRC / "bootstrap" / "storage.py"), "the construction path no longer constructs anything"
