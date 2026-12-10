#!/usr/bin/python3
"""The route-guard predicates (5.2, WK-085 and WK-086): a state-changing route that nobody has to prove anything to.

The claim is about a handler, not about a value: a route accepts POST, PUT, PATCH or DELETE, so it changes state, and the
handler carries no guard of the class the concept names. The two concepts are the two halves of that gap and they are
disjoint on purpose. WK-085 is the route with no authentication guard at all, so the request is served for anyone who can
reach it. WK-086 is the route that authenticates the caller and then never asks whether this caller may make this change,
so any signed-in account can perform it.

Both are read from the decorators on the handler, from the calls and attribute reads in its body, and from the denial it
raises. A route that names no state-changing method, in its decorator or in a test of the request's method, is read as
read-only and is not this shape.

Two things the concept does not claim, and the records say so. The scan hands a check one file at a time, so a guard
applied by a blueprint, a router, a middleware list or a decorator defined in another module is invisible, and the rule
reports the route as unguarded. And a write that is meant to be reachable without a session - a sign-in, a registration, a
password reset, a webhook that verifies its own signature - is named as such by the handler's own name, which is a
convention this rule reads rather than a proof it makes.

It borrows only what a handler is, how a call is named, and how a route's methods are read from the modules that already
own those rules, which is where every other flow concept reads them too.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass

from csrf_policy import _body_methods, _methods
from route_sink import _call_names, _handlers, _imports, _walk_body


@dataclass(frozen=True)
class RouteGuardConcept:
    """One rule: which class of guard is missing, and which spellings of it the rule accepts as present."""

    id: str
    weakness_id: str
    #: Which guard the concept requires and does not find: ``authentication`` or ``authorization``.
    guard: str
    #: The decorators that carry an authentication guard.
    auth_decorators: frozenset[str]
    #: The calls that authenticate the caller, in the handler's own body.
    auth_calls: frozenset[str]
    #: The attributes whose read is an authentication check, as ``current_user.is_authenticated`` is.
    auth_attributes: frozenset[str]
    #: The decorators that carry an authorization guard: a permission, a role, an ownership test.
    authorization_decorators: frozenset[str]
    authorization_calls: frozenset[str]
    authorization_attributes: frozenset[str]
    #: The decorators that name one HTTP method in the decorator itself, as Flask 2's ``@app.post`` does.
    method_decorators: frozenset[str]
    #: The methods that change state. A route that accepts none of them is not this shape.
    state_changing_methods: frozenset[str]
    #: Handler names that say the write is meant to be public, so a guard on them is not owed.
    public_names: frozenset[str]

    @property
    def sink_calls(self) -> frozenset[str]:
        """The calls this concept reads: a guard named in the handler's own body is the thing it looks for."""
        return self.auth_calls | self.authorization_calls


@dataclass(frozen=True)
class Unguarded:
    """One state-changing route the concept reports, and where the handler is written."""

    function: str
    line: int
    column: int
    methods: tuple[str, ...]
    message: str


def _chain(node: ast.AST) -> list[str]:
    """The name parts of an attribute chain, outermost last: ``auth.login_required`` reads as two parts."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return list(reversed(parts))


def _decorated(handler: ast.FunctionDef | ast.AsyncFunctionDef, names: frozenset[str]) -> bool:
    """Whether one of the handler's decorators is a guard, by the last name of its chain.

    The last part is what is read, so ``@auth.login_required`` and ``@login_required`` are both the guard, and a decorator
    that merely contains the word - ``@cache.permission_required_hint`` - is not, because it does not end in it.
    """
    for decorator in handler.decorator_list:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        parts = _chain(target)
        if parts and parts[-1] in names:
            return True
    return False


def _calls(handler: ast.FunctionDef | ast.AsyncFunctionDef, names: frozenset[str],
           imports: dict[str, str]) -> bool:
    """Whether the handler's body calls one of the guards, with the name the import resolves to."""
    for node in _walk_body(handler):
        if isinstance(node, ast.Call) and (_call_names(node, imports) & names):
            return True
    return False


def _attributes(handler: ast.FunctionDef | ast.AsyncFunctionDef, names: frozenset[str]) -> bool:
    """Whether the handler reads one of the attributes that carry the check, as ``user.is_authenticated`` does."""
    for node in _walk_body(handler):
        if isinstance(node, ast.Attribute) and node.attr in names:
            return True
    return False


def _denial(handler: ast.FunctionDef | ast.AsyncFunctionDef, codes: frozenset[int]) -> bool:
    """Whether the handler refuses the request outright: ``abort(401)``, ``abort(403)``, ``raise Forbidden``.

    A handler that turns the request away with a status the caller can read has made the decision the guard would make,
    so the rule reads that as the guard rather than reporting the route.
    """
    for node in _walk_body(handler):
        if isinstance(node, ast.Call):
            for argument in [*node.args, *(keyword.value for keyword in node.keywords)]:
                if isinstance(argument, ast.Constant) and argument.value in codes:
                    return True
        if isinstance(node, ast.Raise) and isinstance(node.exc, (ast.Call, ast.Name)):
            target = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
            parts = _chain(target)
            if parts and parts[-1].lower() in {"unauthorized", "forbidden", "notauthorized", "permissiondenied"}:
                return True
    return False


def _authenticated(handler: ast.FunctionDef | ast.AsyncFunctionDef, concept: RouteGuardConcept,
                   imports: dict[str, str]) -> bool:
    """Whether the handler proves the caller is signed in."""
    return (_decorated(handler, concept.auth_decorators)
            or _calls(handler, concept.auth_calls, imports)
            or _attributes(handler, concept.auth_attributes)
            or _denial(handler, frozenset({401, 403})))


def _authorized(handler: ast.FunctionDef | ast.AsyncFunctionDef, concept: RouteGuardConcept,
                imports: dict[str, str]) -> bool:
    """Whether the handler decides that this caller may make this change."""
    return (_decorated(handler, concept.authorization_decorators)
            or _calls(handler, concept.authorization_calls, imports)
            or _attributes(handler, concept.authorization_attributes)
            or _denial(handler, frozenset({403})))


def _public(handler: ast.FunctionDef | ast.AsyncFunctionDef, concept: RouteGuardConcept) -> bool:
    """Whether the handler's own name says the write is meant to be reachable without a session."""
    return any(word in handler.name.lower() for word in concept.public_names)


def _registered_on_an_object(handler: ast.FunctionDef | ast.AsyncFunctionDef, concept: "RouteGuardConcept") -> bool:
    """Whether the decorator that registers this handler reaches through an object, as ``@app.route`` does.

    The receiver is what says the decorator is a framework route rather than a helper the file defines for itself, so a
    bare ``@route`` is not read. Only a decorator whose own last name is a route name counts: another decorator on the
    handler that happens to be an attribute - ``@csrf.exempt`` beside a bare ``@route`` - does not make the route one.
    """
    names = {"route", "get", *concept.method_decorators}
    for decorator in handler.decorator_list:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        parts = _chain(target)
        if len(parts) >= 2 and parts[-1] in names:
            return True
    return False


def unguarded_routes(tree: ast.Module, concept: RouteGuardConcept, *, filename: str = "<source>") -> list[Unguarded]:
    """Every state-changing route in this tree whose handler is missing the guard the concept names."""
    imports = _imports(tree)
    found: list[Unguarded] = []
    for handler in _handlers(tree):
        if not _registered_on_an_object(handler, concept):
            continue
        methods = _methods(handler, concept) | _body_methods(handler)
        if not (methods & concept.state_changing_methods):
            continue
        if _public(handler, concept):
            continue
        if concept.guard == "authentication":
            missing = not _authenticated(handler, concept, imports)
        else:
            # The pair is disjoint: this concept is the route that authenticates the caller and then never asks whether
            # this caller may make this change. A route with no authentication at all is WK-085's, not this one's.
            missing = _authenticated(handler, concept, imports) and not _authorized(handler, concept, imports)
        if not missing:
            continue
        if concept.guard == "authentication":
            message = "this route changes state and its handler never proves the caller is signed in"
        else:
            message = ("this route changes state, authenticates the caller, and never checks that this caller may "
                       "make the change")
        found.append(Unguarded(function=handler.name, line=handler.lineno, column=handler.col_offset,
                               methods=tuple(sorted(methods & concept.state_changing_methods)), message=message))
    return found
