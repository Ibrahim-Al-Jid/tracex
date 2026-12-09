"""A test that names a file in this repository must name one that is there.

The restructure moves modules, and the tests that read a module's own source are the ones a move breaks without touching an
import: ``test_be04_deletion_conditions`` reads the context module's text to check what it does not do, and it kept naming
the path the module had before the move. Nothing failed until that test ran, and only on the machine that ran it.

The rule here is narrow on purpose. A path is a claim about this repository only when it is anchored on the repository: on
``repo_root()``, or on ``Path(__file__).resolve().parents[n]``, or on a constant built from one of those. A path anchored
on a ``tmp_path`` fixture is a fixture, not a claim, which is why the seventeen fake catalogue and source paths the
checkers' own tests write are not reported. The check folds the literal ``/`` chain from its anchor, so it sees both
``repo_root() / "backend" / "src" / "tracex" / "x.py"`` and ``SRC = BACKEND / "src" / "tracex"`` used later.

Two shapes count as a claim, and both are resolved against every base a path in this repository can be written from: the
repository root, ``backend``, ``backend/src``, and the package ``backend/src/tracex``. The first is an anchored ``/``
chain. The second is a module-level tuple, list or set of strings that the same module joins onto an anchored base, as
``for relative in BOUNDARIES: path = SRC / relative`` does: each element is then a path in this repository, written from
whichever base the anchored name points at. A string that is only ever joined onto a ``tmp_path`` fixture stays a
fixture, and an element with no separator or no suffix (``"completed"``, ``"static_analysis"``) is a name, not a path.
"""
from __future__ import annotations

import ast
from pathlib import Path

TESTS = Path(__file__).resolve().parent
REPO = TESTS.parents[1]
ROOTS = (REPO, REPO / "backend", REPO / "backend" / "src")
PACKAGE = REPO / "backend" / "src" / "tracex"
#: Every base a path in this repository is written from, so a package-relative path is checked rather than skipped.
BASES = (*ROOTS, PACKAGE)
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


def _string_containers(tree: ast.Module) -> dict[str, list[str]]:
    """Module-level tuples, lists and sets of string literals, by name: the shape a list of paths is written in."""
    found: dict[str, list[str]] = {}
    for node in tree.body:
        target: str | None = None
        value: ast.expr | None = None
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            target, value = node.targets[0].id, node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target, value = node.target.id, node.value
        if target is None or not isinstance(value, (ast.Tuple, ast.List, ast.Set)):
            continue
        elements = [e.value for e in value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
        if elements:
            found[target] = elements
    return found


def _joined_containers(tree: ast.Module, containers: dict[str, list[str]], anchors: dict[str, bool]) -> list[str]:
    """The containers this module joins onto an anchored base: their elements are paths in this repository.

    A list of paths is read through a loop rather than indexed, so the name joined to the base is the loop variable and
    not the container. Both spellings are followed: ``SRC / BOUNDARIES[0]`` and ``for relative in BOUNDARIES: SRC /
    relative`` are the same claim about the same strings.
    """
    iterated: dict[str, str] = {}
    for node in ast.walk(tree):
        if (isinstance(node, ast.For) and isinstance(node.target, ast.Name) and isinstance(node.iter, ast.Name)
                and node.iter.id in containers):
            iterated[node.target.id] = node.iter.id
    joined = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.BinOp) or not isinstance(node.op, ast.Div) or not isinstance(node.right, ast.Name):
            continue
        name = node.right.id
        container = name if name in containers else iterated.get(name)
        if container is not None and _anchor_of(node.left, anchors):
            joined.append(container)
    return joined


def _is_path(element: str) -> bool:
    """A separator and a suffix: ``agents/context.py`` is a path, ``completed`` and ``static_analysis`` are names."""
    return "/" in element and not element.startswith("/") and ".." not in element and "." in element.rsplit("/", 1)[-1]


def _dead_paths(source: str) -> list[str]:
    tree = ast.parse(source)
    anchors = _module_anchors(tree)
    containers = _string_containers(tree)
    dead = []
    for node in ast.walk(tree):
        if not _anchor_of(node, anchors):
            continue
        tail = _tail(node)
        if tail is None or not tail.startswith(WATCHED):
            continue
        if any((base / tail).exists() for base in BASES):
            continue
        dead.append(f"line {getattr(node, 'lineno', '?')}: {tail}")
    for name in _joined_containers(tree, containers, anchors):
        for element in containers[name]:
            if not _is_path(element):
                continue
            if any((base / element).exists() for base in BASES):
                continue
            dead.append(f"{name}: {element}")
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


def test_the_checker_reports_a_dead_path_in_a_joined_container() -> None:
    """Mutation: a boundary list is where the last dead path hid, because a bare string is not a ``/`` chain."""
    source = (
        "from pathlib import Path\n"
        "SRC = Path(__file__).resolve().parents[1] / 'src' / 'tracex'\n"
        "BOUNDARIES = ('agents/context.py', 'deterministic/adjudicate/policy.py', 'completed')\n"
        "for relative in BOUNDARIES:\n"
        "    path = SRC / relative\n"
    )
    dead = _dead_paths(source)
    assert dead == ["BOUNDARIES: deterministic/adjudicate/policy.py"], dead


def test_every_anchored_source_path_in_the_tests_resolves() -> None:
    """Mutation: move a module and leave a test naming its old path, and this fails with the file and the line."""
    offenders = []
    for path in sorted(TESTS.rglob("*.py")):
        for site in _dead_paths(path.read_text()):
            offenders.append(f"{path.relative_to(REPO)}: {site}")
    assert offenders == [], "\n".join(offenders)
