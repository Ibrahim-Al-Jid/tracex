"""No route builds an event loop of its own.

Two handlers called ``asyncio.run`` to reach the model gateway: a loop built and torn down per request, and any client
object the gateway created used on a different loop from the next request's. A route that needs an await is async; one
that needs a blocking call runs it in a thread. This walks every route module for the call, so the pattern cannot come
back in a new handler.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROUTES = Path(__file__).resolve().parents[1] / "src" / "tracex" / "api" / "routes"


def asyncio_run_calls(tree: ast.AST) -> list[int]:
    found = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "run"
                and isinstance(node.func.value, ast.Name) and node.func.value.id == "asyncio"):
            found.append(node.lineno)
    return found


def test_no_route_module_calls_asyncio_run() -> None:
    offenders = {}
    for path in sorted(ROUTES.glob("*.py")):
        calls = asyncio_run_calls(ast.parse(path.read_text(encoding="utf-8")))
        if calls:
            offenders[path.name] = calls
    assert not offenders, f"a route builds its own event loop: {offenders}"


def test_the_walk_would_find_one() -> None:
    # The detector is what makes the test above mean anything, so it is proved against a call it must see.
    assert asyncio_run_calls(ast.parse("import asyncio\nasyncio.run(work())\n")) == [2]
