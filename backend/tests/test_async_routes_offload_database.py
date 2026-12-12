"""An async route does not run its database work on the event loop.

One handler was async for the request body and then called synchronous SQLAlchemy on the request's connection for every
query: one worker serialising every concurrent upload behind its own queries, and uploads are the traffic that arrives in
parallel. This walks every async handler in the route modules and requires each use of the connection to sit inside a
function handed to ``asyncio.to_thread``.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROUTES = Path(__file__).resolve().parents[1] / "src" / "tracex" / "api" / "routes"
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)


def parents_of(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    parents: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    return parents


def offloaded(fn: ast.AST) -> set[int]:
    """The nested functions of ``fn`` that are handed to asyncio.to_thread, by reference or by name."""
    nested = {node.name: node for node in ast.walk(fn) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    found: set[int] = set()
    for call in ast.walk(fn):
        if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "to_thread"
                and call.args):
            continue
        argument = call.args[0]
        if isinstance(argument, FUNCTIONS):
            found.add(id(argument))
        elif isinstance(argument, ast.Name) and argument.id in nested:
            found.add(id(nested[argument.id]))
    return found


def offenders(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    parents = parents_of(tree)
    found: list[str] = []
    for fn in [node for node in ast.walk(tree) if isinstance(node, ast.AsyncFunctionDef)]:
        moved = offloaded(fn)
        for node in ast.walk(fn):
            if not (isinstance(node, ast.Name) and node.id == "conn"):
                continue
            holder = node
            while holder in parents and not isinstance(holder, FUNCTIONS):
                holder = parents[holder]
            if isinstance(holder, FUNCTIONS) and id(holder) not in moved:
                found.append(f"{path.name}:{node.lineno} {fn.name} uses the connection on the event loop")
    return found


def test_no_async_route_touches_the_connection_on_the_event_loop() -> None:
    found = [line for path in sorted(ROUTES.glob("*.py")) for line in offenders(path)]
    assert not found, found


def test_the_walk_sees_a_direct_use_and_accepts_an_offloaded_one() -> None:
    direct = ast.parse("async def h(conn):\n    conn.execute('x')\n")
    tree = ast.parse("async def h(conn):\n    await asyncio.to_thread(lambda: conn.execute('x'))\n")
    assert offenders_from(direct) == 1
    assert offenders_from(tree) == 0


def offenders_from(tree: ast.AST) -> int:
    parents = parents_of(tree)
    count = 0
    for fn in [node for node in ast.walk(tree) if isinstance(node, ast.AsyncFunctionDef)]:
        moved = offloaded(fn)
        for node in ast.walk(fn):
            if isinstance(node, ast.Name) and node.id == "conn":
                holder = node
                while holder in parents and not isinstance(holder, FUNCTIONS):
                    holder = parents[holder]
                if isinstance(holder, FUNCTIONS) and id(holder) not in moved:
                    count += 1
    return count
