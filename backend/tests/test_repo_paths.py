"""A test that names a file in this repository must name one that is there.

The restructure moves modules, and the tests that read a module's own source are the ones a move breaks without touching an
import: ``test_be04_deletion_conditions`` reads the context module's text to check what it does not do, and it kept naming
the path the module had before the move. Nothing failed until that test ran, and only on the machine that ran it.

The rule here is narrow on purpose. A path is a claim about this repository only when it is anchored on the repository: on
``repo_root()``, or on ``Path(__file__).resolve().parents[n]``, or on a constant built from one of those. A path anchored
on a ``tmp_path`` fixture is a fixture, not a claim, which is why the seventeen fake catalogue and source paths the
checkers' own tests write are not reported. The check folds the literal ``/`` chain from its anchor, so it sees both
``repo_root() / "backend" / "src" / "tracex" / "x.py"`` and ``SRC = BACKEND / "src" / "tracex"`` used later.
"""
from __future__ import annotations

import ast
from pathlib import Path

TESTS = Path(__file__).resolve().parent
REPO = TESTS.parents[1]
ROOTS = (REPO, REPO / "backend", REPO / "backend" / "src")
WATCHED = ("src/tracex", "tracex/", "backend/src", "backend/migrations", "loadtest/", "catalog/", "sandbox/", "scripts/")


def _anchor_of(node: ast.AST, anchors: dict[str, bool]) -> bool:
    """Whether a ``/`` chain starts at this repository rather than at a temporary directory."""
    if isinstance(node, ast.Name):
        return anchors.get(node.id, False)
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Attribute):
            # Path(__file__).resolve() and friends: the anchor is what the method is called on.
            return _anchor_of(func.value, anchors)
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
        if name == "repo_root":
            return True
        if name == "Path":
            # Path(__file__) is this repository; Path(some_fixture) is not.
            if len(node.args) == 1 and isinstance(node.args[0], ast.Name) and node.args[0].id == "__file__":
                return True
            return bool(node.args) and _anchor_of(node.args[0], anchors)
        return False
    if isinstance(node, ast.Attribute):
        # Path(__file__).resolve().parents[n]
        if node.attr == "parents":
            return _anchor_of(node.value, anchors)
        if node.attr in {"resolve", "parent", "absolute"}:
            return _anchor_of(node.value, anchors)
        return False
    if isinstance(node, ast.Subscript):
        return _anchor_of(node.value, anchors)  # parents[1]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return _anchor_of(node.left, anchors)
    return False


def _tail(node: ast.AST) -> str | None:
    """The literal tail of a ``/`` chain, with the anchored base dropped."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Path" and len(node.args) == 1:
        return _tail(node.args[0])
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        right = _tail(node.right)
        if right is None:
            return None
        left = _tail(node.left)
        if left is None:
            return right.lstrip("/")
        return left.rstrip("/") + "/" + right.lstrip("/")
    return None


def _module_anchors(tree: ast.Module) -> dict[str, bool]:
    anchors: dict[str, bool] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            anchors[node.targets[0].id] = _anchor_of(node.value, anchors)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            anchors[node.target.id] = _anchor_of(node.value, anchors)
    return anchors


def _dead_paths(source: str) -> list[str]:
    tree = ast.parse(source)
    anchors = _module_anchors(tree)
    dead = []
    for node in ast.walk(tree):
        if not _anchor_of(node, anchors):
            continue
        tail = _tail(node)
        if tail is None or not tail.startswith(WATCHED):
            continue
        if any((root / tail).exists() for root in ROOTS):
            continue
        dead.append(f"line {getattr(node, 'lineno', '?')}: {tail}")
    return dead


def test_the_checker_reports_a_path_that_is_not_there() -> None:
    """Mutation: point an anchored path at a file that does not exist, and this fails."""
    source = (
        "from tracex.core.limits import repo_root\n"
        "MISSING = repo_root() / 'backend' / 'src' / 'tracex' / 'gone.py'\n"
    )
    dead = _dead_paths(source)
    assert len(dead) == 1, dead
    assert "gone.py" in dead[0]


def test_every_anchored_source_path_in_the_tests_resolves() -> None:
    """Mutation: move a module and leave a test naming its old path, and this fails with the file and the line."""
    offenders = []
    for path in sorted(TESTS.rglob("*.py")):
        for site in _dead_paths(path.read_text()):
            offenders.append(f"{path.relative_to(REPO)}: {site}")
    assert offenders == [], "\n".join(offenders)
