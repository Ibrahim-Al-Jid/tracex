#!/usr/bin/python3
"""The authorization-role predicate: a role or permission from the request deciding a privileged action (detection catalogue, step 1.6).

Every sink the flow predicate knows is a call, and an authorization decision is usually a comparison, which is not a call
at all: ``if request.args["role"] == "admin"`` has no sink to name. This predicate reads the comparison itself. It reports
an if test whose operand is the request's own value and whose branch performs a state-changing or privileged call the
concept names, so the decision the branch depends on is the caller's value.

A role the server established - request.session, request.user, request.auth, request.identity, request.state, g, app,
config - is never a source, which is the distinction the concept rests on. A handler parameter is not seeded as caller
data in this version, so a privilege value bound straight to a route parameter is not reported; the record states that as
a known gap rather than as a safe form.

The narrowing is the claim: the compared value comes from the request, the comparison guards an action the concept lists,
and the action runs in the branch the comparison opens. This does not find every authorization path in a handler, and it
says so in the record rather than claiming the handler's access control was reviewed.

It shares no state with the other predicates and changes none of them: the handlers, the imports and the call-name helpers
come from the flow predicate as they are, and a concept that names no action never reaches this file.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass, field

from route_sink import _call_names, _handlers, _imports, _walk_body

#: The request properties whose contents are the caller's.
REQUEST_PROPERTIES = frozenset({"args", "form", "values", "json", "data", "files", "query", "params", "GET", "POST",
                                "cookies", "headers", "body", "get_json"})

#: Methods on a request object that return the caller's value, including the header and argument readers.
REQUEST_CALLS = frozenset({"get", "get_json", "getlist", "get_data"})

#: The names a request object is bound to.
REQUEST_OBJECTS = frozenset({"request", "req"})

#: The attributes of a request object that hold state the server established, not values the caller sent. A role read from
#: any of these is the server-side counterpart and is never a source, which is the distinction the whole concept rests on:
#: ``request.session["role"]`` and ``request.user.role`` are quiet, ``request.args["role"]`` is not.
SERVER_SIDE = frozenset({"session", "user", "auth", "identity", "state", "app", "config", "g", "current_user"})


@dataclass(frozen=True)
class AuthzConcept:
    """One authorization concept: the actions a decision guards, and the words a role or permission is named with."""

    id: str
    weakness_id: str
    action_calls: frozenset[str]
    role_hints: tuple[str, ...] = ()
    request_properties: frozenset[str] = field(default_factory=lambda: REQUEST_PROPERTIES)


@dataclass(frozen=True)
class AuthzDecision:
    """One comparison of a request-supplied value opening a branch that performs a privileged action."""

    function: str
    sink: str
    line: int
    column: int

    @property
    def message(self) -> str:
        return "a value from the request decides this branch, which performs a privileged action"


def _is_request(node: ast.AST, imports: dict[str, str]) -> bool:
    if not isinstance(node, ast.Name):
        return False
    if node.id in REQUEST_OBJECTS:
        return True
    resolved = imports.get(node.id, node.id)
    return resolved.rsplit(".", 1)[-1] in REQUEST_OBJECTS


def _source(node: ast.AST, concept: AuthzConcept, imports: dict[str, str]) -> bool:
    """A read of the caller's value: a request property, or a method on the request object that returns one."""
    if isinstance(node, ast.Attribute):
        if node.attr in SERVER_SIDE:
            return False
        return node.attr in concept.request_properties and _is_request(node.value, imports)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in REQUEST_CALLS:
        return _is_request(node.func.value, imports) or _source(node.func.value, concept, imports)
    return False


def _derived(node: ast.AST, tainted: set[str], concept: AuthzConcept, imports: dict[str, str]) -> bool:
    """Whether this expression is the caller's value, or built only from it."""
    if isinstance(node, ast.Name):
        return node.id in tainted
    if _source(node, concept, imports):
        return True
    if isinstance(node, ast.Subscript):
        return _derived(node.value, tainted, concept, imports)
    if isinstance(node, ast.Attribute):
        return _derived(node.value, tainted, concept, imports)
    if isinstance(node, ast.BinOp):
        return _derived(node.left, tainted, concept, imports) or _derived(node.right, tainted, concept, imports)
    if isinstance(node, ast.Call):
        names = _call_names(node, imports)
        if names & {"lower", "upper", "strip", "str", "get", "getlist", "get_json", "decode", "encode", "bool"}:
            args = list(node.args) + [kw.value for kw in node.keywords]
            return any(_derived(arg, tainted, concept, imports) for arg in args) or _derived(node.func, tainted, concept, imports)
        if isinstance(node.func, ast.Attribute):
            return _derived(node.func.value, tainted, concept, imports)
    return False


def _named_role(node: ast.AST, concept: AuthzConcept) -> bool:
    """Whether a name in this expression speaks of a role, a permission or a privilege."""
    for child in ast.walk(node):
        if isinstance(child, ast.Name) and any(hint in child.id.lower() for hint in concept.role_hints):
            return True
        if isinstance(child, ast.Attribute) and any(hint in child.attr.lower() for hint in concept.role_hints):
            return True
        if isinstance(child, ast.Constant) and isinstance(child.value, str) \
                and any(hint in child.value.lower() for hint in concept.role_hints):
            return True
    return False


def _actions(node: ast.AST, concept: AuthzConcept, imports: dict[str, str]) -> str | None:
    """The first privileged action call inside this branch, by the name the concept lists."""
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            names = _call_names(child, imports) & concept.action_calls
            if names:
                return min(names)
    return None


def decisions(tree: ast.Module, concept: AuthzConcept, *, filename: str = "<source>") -> list[AuthzDecision]:
    """Every request-derived test that opens a branch performing a privileged action, in source order."""
    imports = _imports(tree)
    found: list[AuthzDecision] = []
    for handler in _handlers(tree):
        # Handler parameters are not seeded as caller data in this version. A privilege value bound straight to a route
        # parameter is therefore not reported, which the record states as a known gap rather than as a safe form.
        tainted: set[str] = set()
        statements = sorted((n for n in _walk_body(handler) if hasattr(n, "lineno")), key=lambda n: (n.lineno, n.col_offset))
        for node in statements:
            if isinstance(node, ast.Assign):
                if _derived(node.value, tainted, concept, imports):
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            tainted.add(target.id)
                continue
            if not isinstance(node, ast.If):
                continue
            if not _named_role(node.test, concept):
                continue
            compared = False
            if isinstance(node.test, ast.Compare):
                compared = any(_derived(operand, tainted, concept, imports)
                               for operand in [node.test.left, *node.test.comparators])
            elif isinstance(node.test, ast.Call):
                # Two call shapes: an authorization call taking the caller's value, has_permission(request.args["perm"]),
                # and the caller's own flag read through it, if request.args.get("is_admin"): .
                args = list(node.test.args) + [kw.value for kw in node.test.keywords]
                compared = _source(node.test, concept, imports) or any(
                    _derived(arg, tainted, concept, imports) for arg in args)
            else:
                compared = _derived(node.test, tainted, concept, imports)
            if not compared:
                continue
            action = _actions(ast.Module(body=node.body, type_ignores=[]), concept, imports)
            if action is None:
                continue
            found.append(AuthzDecision(function=handler.name, sink=action, line=node.test.lineno, column=node.test.col_offset))
    found.sort(key=lambda r: (r.line, r.column))
    return found
