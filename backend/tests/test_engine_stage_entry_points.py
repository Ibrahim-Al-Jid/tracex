"""Every public function a stage module offers is called from outside its own definition.

``validation.analyse`` was a full wrapper with the stage signature, documented for callers that want no stage row
between the two halves, and nothing called it: the pipeline calls ``run_specialists`` and ``validate`` directly. A
function that looks like the way in, and silently gives no stage rows and no fencing, is worse than no function at
all. This holds the stage modules to what is actually reachable.
"""

from __future__ import annotations

import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
STAGES = BACKEND / "src" / "tracex" / "engine" / "stages"
SOURCES = [*(BACKEND / "src").rglob("*.py"), *(BACKEND / "tests").rglob("*.py")]


def _stage_functions() -> dict[str, str]:
    """Public functions a stage module defines at module level, by name, with the module that defines them."""
    out: dict[str, str] = {}
    for path in sorted(STAGES.glob("*.py")):
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and not node.name.startswith("_"):
                out[node.name] = path.name
    return out


def _references(name: str) -> int:
    """How often the name is used in code: a name, an attribute or an import, never a mention in prose.

    A comment saying a check does not analyse a format is not a caller, so the walk reads the syntax tree and not the
    file's text.
    """
    count = 0
    for path in SOURCES:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == name:
                continue
            referenced = ((isinstance(node, ast.Name) and node.id == name)
                          or (isinstance(node, ast.Attribute) and node.attr == name)
                          or (isinstance(node, ast.alias) and name in (node.name, node.asname)))
            count += 1 if referenced else 0
    return count


def test_every_public_stage_function_has_a_caller() -> None:
    orphans = sorted(name for name in _stage_functions() if _references(name) == 0)
    assert orphans == [], f"stage entry points nothing calls: {orphans}"
