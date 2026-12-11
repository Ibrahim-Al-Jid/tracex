"""One definition of the methods that carry no CSRF token, so a module cannot look like it enforces method safety.

Four route modules each declared their own ``SAFE_METHODS`` and never read it. The set is a statement about how a
request is checked, so it belongs with the policy in ``tracex.security.authz_matrix``; a copy in a route module is a
second answer to the same question that nothing keeps true.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "tracex"
OWNER = "security/authz_matrix.py"


def _definitions() -> dict[str, list[str]]:
    """Every module-level assignment of SAFE_METHODS, by the file that makes it."""
    found: dict[str, list[str]] = {}
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            targets = []
            if isinstance(node, ast.Assign):
                targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                targets = [node.target.id]
            if "SAFE_METHODS" in targets:
                found.setdefault(path.relative_to(SRC).as_posix(), []).append("SAFE_METHODS")
    return found


def test_the_safe_methods_are_declared_once_and_where_the_policy_lives() -> None:
    assert _definitions() == {OWNER: ["SAFE_METHODS"]}


def test_the_api_reads_the_policy_rather_than_its_own_copy() -> None:
    """The gate that uses the set imports it, so the two cannot drift apart."""
    deps = (SRC / "api" / "deps.py").read_text(encoding="utf-8")
    assert "from tracex.security.authz_matrix import SAFE_METHODS" in deps
    assert "request.method not in SAFE_METHODS" in deps
